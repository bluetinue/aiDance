"""学员侧服务（13-01 / 13-02 / 13-06 / 13-07）：课程、提交练习、处理进度与改进报告。"""
import logging
from typing import Any, Dict, List, Optional

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.config.config import settings
from app.core.enums import (
    JobType,
    StudentCourseStatus,
    StudentTaskStatus,
    SubmissionFailReason,
    SubmissionStage,
    SubmissionStatus,
    VideoSource,
)
from app.core.error_code import ErrorCode
from app.core.exceptions import BusinessException, NotFoundException
from app.db.models.course import LearningTask
from app.db.models.practice import EvaluationReport, PracticeSubmission
from app.db.models.user import User
from app.db.repositories.course_repository import CourseRepository
from app.db.repositories.practice_repository import (
    EvaluationReportRepository,
    PracticeSubmissionRepository,
)
from app.service.practice_session_service import session_manager
from app.service.progress_service import AccessService, StudentProgress
from app.service.serializers import course_base, fmt_dt, task_base
from app.service.teacher_service import video_suffix
from app.storage.file_storage import get_storage
from app.workers.job_queue import job_queue

logger = logging.getLogger(__name__)


def _actions(status: StudentTaskStatus, has_demo: bool) -> List[str]:
    """任务卡操作：未开始 / 进行中 → 提交练习；已提交 → 查看进度；已批阅 → 查看报告。"""
    actions = ["view_demo"] if has_demo else []
    if status == StudentTaskStatus.REVIEWED:
        actions.append("view_report")
    elif status == StudentTaskStatus.SUBMITTED:
        actions.append("view_progress")
    elif has_demo:
        actions.append("submit_practice")
    return actions


def submission_to_dict(sub: PracticeSubmission, task: Optional[LearningTask], report_id: Optional[int]) -> Dict[str, Any]:
    """13-06 处理进度。"""
    stages = list(SubmissionStage)
    current = stages.index(SubmissionStage(sub.stage))
    items = []
    for i, s in enumerate(stages):
        if sub.status == SubmissionStatus.SUCCEEDED.value or i < current:
            state = "done"
        elif i == current:
            state = "failed" if sub.status == SubmissionStatus.FAILED.value else "running"
        else:
            state = "pending"
        items.append({"code": s.value, "label": s.label, "state": state})
    done = sum(1 for s in items if s["state"] == "done")
    source = VideoSource(sub.source)
    exits: List[str] = []
    if sub.status == SubmissionStatus.FAILED.value:
        exits = ["retry", "re_record"] if source == VideoSource.RECORD else ["re_upload", "back_to_course"]
    return {
        "id": sub.id,
        "task_id": sub.task_id,
        "task_name": task.name if task else None,
        "course_id": task.course_id if task else None,
        "source": source.to_dict(),
        "status": SubmissionStatus(sub.status).to_dict(),
        "progress": round(done / len(stages) * 100),
        "stages": items,
        "failure_reason": SubmissionFailReason(sub.failure_reason).to_dict() if sub.failure_reason else None,
        "failure_exits": exits,
        "report_id": report_id,
        "preview": sub.preview,
        "created_at": fmt_dt(sub.created_at),
        "finished_at": fmt_dt(sub.finished_at),
    }


def report_to_dict(report: EvaluationReport, task: LearningTask, course_name: str) -> Dict[str, Any]:
    """13-07 改进报告。"""
    return {
        "id": report.id,
        "task_id": task.id,
        "task_name": task.name,
        "task_type": task.task_type,
        "difficulty": task.difficulty,
        "course_id": task.course_id,
        "course_name": course_name,
        "submitted_at": fmt_dt(report.created_at),
        "total_score": report.total_score,
        "dimensions": report.dimensions,
        "completion_ratio": report.completion_ratio,
        "completion_percent": round(report.completion_ratio * 100, 1),
        "sample_frames": report.sample_frames,
        "problems": report.problems,
        "suggestions": report.suggestions,
        "engine": report.engine,
    }


class StudentService:
    """学员侧业务。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.courses = CourseRepository(db)
        self.submissions = PracticeSubmissionRepository(db)
        self.reports = EvaluationReportRepository(db)
        self.access = AccessService(db)

    # ---------------- 课程 ----------------

    def list_courses(self, student: User, status: Optional[StudentCourseStatus]) -> List[Dict[str, Any]]:
        """13-01 我的伴学课程：封面、标签、最佳成绩、学习进度、课程状态。"""
        items = []
        for c in self.courses.list_by_student(student.id):
            progress = StudentProgress(self.db, student.id, c.tasks).course_progress()
            if status and progress["status"]["code"] != status.value:
                continue
            item = course_base(c)
            item["learning_progress"] = progress
            items.append(item)
        return items

    def course_detail(self, student: User, course_id: int) -> Dict[str, Any]:
        """13-02 课程详情：课程信息 + 学习任务（状态、操作、已批阅任务最佳成绩）。"""
        course = self.access.get_course(course_id, student)
        progress = StudentProgress(self.db, student.id, course.tasks)
        data = course_base(course)
        data["learning_progress"] = progress.course_progress()
        tasks = []
        for t in course.tasks:
            status = progress.task_status(t.id)
            item = task_base(t)
            item["status"] = status.to_dict()
            item["actions"] = _actions(status, t.published_demo_id is not None)
            item["best_score"] = progress.best_score(t.id)
            item["latest_submission_id"] = progress.latest_submission_id(t.id)
            report = progress.reports.get(t.id)
            item["report_id"] = report.id if report else None
            tasks.append(item)
        data["tasks"] = tasks
        return data

    # ---------------- 提交练习 ----------------

    def create_submission(
        self, student: User, task_id: int, file: UploadFile, source: VideoSource, session_id: Optional[str]
    ) -> Dict[str, Any]:
        """
        提交练习视频并进入分析队列（13-05 确认提交 / 本地上传 → 13-06）。

        Raises:
            BusinessException: 示范未发布、任务已批阅、已有处理中的提交、文件不合法
        """
        task = self.access.get_task(task_id, student)
        if not task.published_demo_id:
            raise BusinessException("该任务示范尚未发布，暂不能提交", ErrorCode.DEMO_NOT_PUBLISHED)
        if self.reports.get_by_student_task(student.id, task_id):
            raise BusinessException("该任务已批阅，不能重复提交", ErrorCode.TASK_ALREADY_REVIEWED)
        if self.submissions.get_processing(task_id, student.id):
            raise BusinessException("该任务已有练习正在处理，请查看进度", ErrorCode.SUBMISSION_IN_PROGRESS)
        key = get_storage().save_stream(
            file.file, f"submissions/task_{task_id}/student_{student.id}", video_suffix(file), settings.upload_max_bytes
        )
        sub = PracticeSubmission(
            task_id=task_id, student_id=student.id, demo_video_id=task.published_demo_id,
            source=source.value, status=SubmissionStatus.PROCESSING.value, stage=SubmissionStage.UPLOAD.value,
            video_key=key, session_id=session_id if source == VideoSource.RECORD else None,
            preview=session_manager.peek_summary(session_id, student.id, task_id) if source == VideoSource.RECORD else None,
        )
        self.db.add(sub)
        self.db.flush()
        job_queue.enqueue(self.db, JobType.PRACTICE_ANALYSIS, sub.id)
        self.db.commit()
        job_queue.wake()
        logger.info(f"练习提交: submission_id={sub.id}, task_id={task_id}, student_id={student.id}, source={source.value}")
        return submission_to_dict(sub, task, None)

    def _own_submission(self, student: User, submission_id: int) -> PracticeSubmission:
        sub = self.submissions.get(submission_id)
        if sub is None or sub.student_id != student.id:
            raise NotFoundException("提交记录不存在")
        return sub

    def get_submission(self, student: User, submission_id: int) -> Dict[str, Any]:
        """13-06 处理进度。"""
        sub = self._own_submission(student, submission_id)
        report = self.reports.get_by_submission(sub.id)
        return submission_to_dict(sub, self.db.get(LearningTask, sub.task_id), report.id if report else None)

    def retry_submission(self, student: User, submission_id: int) -> Dict[str, Any]:
        """
        现场录制失败后「重试」：复用已上传视频，从上传阶段重新分析。

        Raises:
            BusinessException: 非失败状态、非现场录制、视频已不存在或已有处理中提交
        """
        sub = self._own_submission(student, submission_id)
        if sub.status != SubmissionStatus.FAILED.value:
            raise BusinessException("仅处理失败的提交可以重试", ErrorCode.RETRY_NOT_ALLOWED)
        if sub.source != VideoSource.RECORD.value:
            raise BusinessException("本地上传的练习请重新上传", ErrorCode.RETRY_NOT_ALLOWED)
        if not get_storage().exists(sub.video_key):
            raise BusinessException("原视频已不存在，请重新录制", ErrorCode.RETRY_NOT_ALLOWED)
        if self.reports.get_by_student_task(student.id, sub.task_id):
            raise BusinessException("该任务已批阅，不能重复提交", ErrorCode.TASK_ALREADY_REVIEWED)
        if self.submissions.get_processing(sub.task_id, student.id):
            raise BusinessException("该任务已有练习正在处理", ErrorCode.SUBMISSION_IN_PROGRESS)
        sub.status = SubmissionStatus.PROCESSING.value
        sub.stage = SubmissionStage.UPLOAD.value
        sub.failure_reason = None
        sub.finished_at = None
        job_queue.enqueue(self.db, JobType.PRACTICE_ANALYSIS, sub.id)
        self.db.commit()
        job_queue.wake()
        logger.info(f"练习重试: submission_id={sub.id}")
        return submission_to_dict(sub, self.db.get(LearningTask, sub.task_id), None)

    # ---------------- 改进报告 ----------------

    def get_report_by_task(self, student: User, task_id: int) -> Dict[str, Any]:
        """13-02「查看报告」进入 13-07。"""
        task = self.access.get_task(task_id, student)
        report = self.reports.get_by_student_task(student.id, task_id)
        if report is None:
            raise NotFoundException("该任务报告尚未生成")
        return report_to_dict(report, task, task.course.name)

    def get_report(self, student: User, report_id: int) -> Dict[str, Any]:
        """按报告 ID 查看（站内消息跳转）。"""
        report = self.reports.get(report_id)
        if report is None or report.student_id != student.id:
            raise NotFoundException("报告不存在")
        task = self.access.get_task(report.task_id, student)
        return report_to_dict(report, task, task.course.name)
