"""状态与进度口径（业务文档 §4.7）：全部由明细数据实时推导，不单独落库。"""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.enums import (
    CourseMaterialStatus,
    MaterialStatus,
    StudentCourseStatus,
    StudentTaskStatus,
    SubmissionStatus,
    UserRole,
)
from app.core.exceptions import ForbiddenException, NotFoundException
from app.db.models.course import Course, LearningTask
from app.db.models.user import User
from app.db.repositories.course_repository import (
    CourseMemberRepository,
    CourseRepository,
    LearningTaskRepository,
)
from app.db.repositories.practice_repository import (
    EvaluationReportRepository,
    PracticeSubmissionRepository,
)


class AccessService:
    """课程 / 任务访问权限：讲师只能访问自己负责的课程，学员只能访问自己参与的课程。"""

    def __init__(self, db: Session) -> None:
        self.courses = CourseRepository(db)
        self.tasks = LearningTaskRepository(db)
        self.members = CourseMemberRepository(db)

    def can_access_course(self, course: Course, user: User) -> bool:
        """是否可访问课程。"""
        if user.role == UserRole.ADMIN.value:
            return True
        if user.role == UserRole.TEACHER.value:
            return course.teacher_id == user.id
        return self.members.is_member(course.id, user.id)

    def get_course(self, course_id: int, user: User) -> Course:
        """
        获取有权访问的课程。

        Raises:
            NotFoundException: 课程不存在
            ForbiddenException: 无权访问
        """
        course = self.courses.get_with_tasks(course_id)
        if course is None:
            raise NotFoundException("课程不存在")
        if not self.can_access_course(course, user):
            raise ForbiddenException("无权访问该课程")
        return course

    def get_task(self, task_id: int, user: User) -> LearningTask:
        """获取有权访问的学习任务。"""
        task = self.tasks.get(task_id)
        if task is None:
            raise NotFoundException("学习任务不存在")
        self.get_course(task.course_id, user)
        return task


def material_status(task: LearningTask) -> MaterialStatus:
    """讲师侧任务素材状态：已发布示范即为已上传。"""
    return MaterialStatus.UPLOADED if task.published_demo_id else MaterialStatus.PENDING_UPLOAD


def course_material_progress(tasks: List[LearningTask]) -> Dict[str, Any]:
    """讲师侧课程素材进度 = 已上传任务数 / 任务总数；状态 待上传 / 部分上传 / 已发布。"""
    total = len(tasks)
    uploaded = sum(1 for t in tasks if t.published_demo_id)
    if total == 0 or uploaded == 0:
        status = CourseMaterialStatus.PENDING
    elif uploaded < total:
        status = CourseMaterialStatus.PARTIAL
    else:
        status = CourseMaterialStatus.PUBLISHED
    return {
        "uploaded": uploaded,
        "total": total,
        "percent": round(uploaded / total * 100, 1) if total else 0.0,
        "status": status.to_dict(),
    }


class StudentProgress:
    """学员在一门课程下的任务状态与学习进度。"""

    def __init__(self, db: Session, student_id: int, tasks: List[LearningTask]) -> None:
        task_ids = [t.id for t in tasks]
        self.tasks = tasks
        self.reports = EvaluationReportRepository(db).map_by_student_tasks(student_id, task_ids)
        self.submissions: Dict[int, List[Any]] = {}
        for s in PracticeSubmissionRepository(db).list_by_student_tasks(student_id, task_ids):
            self.submissions.setdefault(s.task_id, []).append(s)

    def task_status(self, task_id: int) -> StudentTaskStatus:
        """
        任务状态：有报告 → 已批阅；有处理中提交 → 已提交；有过提交 → 进行中；否则未开始。
        """
        if task_id in self.reports:
            return StudentTaskStatus.REVIEWED
        subs = self.submissions.get(task_id, [])
        if any(s.status == SubmissionStatus.PROCESSING.value for s in subs):
            return StudentTaskStatus.SUBMITTED
        return StudentTaskStatus.IN_PROGRESS if subs else StudentTaskStatus.NOT_STARTED

    def latest_submission_id(self, task_id: int) -> Optional[int]:
        """最近一次提交 ID（13-02「查看进度」回到 13-06 使用）。"""
        subs = self.submissions.get(task_id, [])
        return subs[0].id if subs else None

    def best_score(self, task_id: int) -> Optional[float]:
        """任务最佳成绩（仅已批阅任务有值）。"""
        report = self.reports.get(task_id)
        return report.total_score if report else None

    def course_progress(self) -> Dict[str, Any]:
        """学习进度 = 已批阅任务数 / 任务总数；课程状态 未开始 / 学习中 / 已完成；课程最佳成绩。"""
        total = len(self.tasks)
        reviewed = sum(1 for t in self.tasks if t.id in self.reports)
        if reviewed == 0:
            status = StudentCourseStatus.NOT_STARTED
        elif reviewed < total:
            status = StudentCourseStatus.LEARNING
        else:
            status = StudentCourseStatus.COMPLETED
        scores = [r.total_score for r in self.reports.values()]
        return {
            "reviewed": reviewed,
            "total": total,
            "percent": round(reviewed / total * 100, 1) if total else 0.0,
            "status": status.to_dict(),
            "best_score": max(scores) if scores else None,
        }

