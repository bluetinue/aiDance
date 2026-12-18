"""讲师侧服务（13-08 ~ 13-12）：伴学课程、示范上传与检测结果。"""
import logging
import os
from typing import Any, Dict, List

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.config.config import settings
from app.core.enums import (
    DemoCheckStage,
    DemoCheckStatus,
    DemoFailReason,
    JobType,
    VideoSource,
)
from app.core.error_code import ErrorCode
from app.core.exceptions import BusinessException, ForbiddenException, NotFoundException
from app.db.models.demo_video import DemoVideo
from app.db.models.user import User
from app.db.repositories.course_repository import CourseRepository
from app.db.repositories.demo_video_repository import DemoVideoRepository
from app.service.progress_service import (
    AccessService,
    course_material_progress,
    material_status,
)
from app.service.serializers import course_base, fmt_dt, task_base
from app.storage.file_storage import get_storage
from app.workers.job_queue import job_queue

logger = logging.getLogger(__name__)

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}


def video_suffix(file: UploadFile) -> str:
    """
    校验并返回视频后缀。

    Raises:
        BusinessException: 不支持的格式
    """
    suffix = os.path.splitext(file.filename or "")[1].lower()
    if not suffix and file.content_type and "webm" in file.content_type:
        suffix = ".webm"
    if suffix not in VIDEO_SUFFIXES:
        raise BusinessException(f"不支持的视频格式：{suffix or '未知'}", ErrorCode.UNSUPPORTED_FILE_TYPE)
    return suffix


def demo_check_to_dict(demo: DemoVideo) -> Dict[str, Any]:
    """示范检测进度与结果（13-11 / 13-12）。"""
    stages = [s for s in DemoCheckStage]
    current = stages.index(DemoCheckStage(demo.stage))
    stage_items = []
    for i, s in enumerate(stages):
        if demo.status == DemoCheckStatus.PASSED.value or i < current:
            state = "done"
        elif i == current:
            state = "failed" if demo.status == DemoCheckStatus.FAILED.value else "running"
        else:
            state = "pending"
        stage_items.append({"code": s.value, "label": s.label, "state": state})
    done = sum(1 for s in stage_items if s["state"] == "done")
    title = None
    if demo.status == DemoCheckStatus.PASSED.value:
        title = "示范视频录制成功" if demo.source == VideoSource.RECORD.value else "视频上传成功"
    return {
        "id": demo.id,
        "task_id": demo.task_id,
        "source": VideoSource(demo.source).to_dict(),
        "status": DemoCheckStatus(demo.status).to_dict(),
        "progress": round(done / len(stages) * 100),
        "stages": stage_items,
        "failure_reason": DemoFailReason(demo.failure_reason).to_dict() if demo.failure_reason else None,
        "failure_detail": demo.failure_detail,
        "checks": demo.checks or {},
        "duration_sec": demo.duration_sec,
        "video_url": get_storage().url(demo.video_key) if demo.status == DemoCheckStatus.PASSED.value else None,
        "success_title": title,
        "published_at": fmt_dt(demo.published_at),
        "created_at": fmt_dt(demo.created_at),
    }


class TeacherService:
    """讲师侧业务。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.courses = CourseRepository(db)
        self.demos = DemoVideoRepository(db)
        self.access = AccessService(db)

    def list_courses(self, teacher: User) -> List[Dict[str, Any]]:
        """13-08 我负责的伴学课程：类型 / 难度 / 示范时长标签、任务数、示范视频进度、课程状态。"""
        items = []
        for c in self.courses.list_by_teacher(teacher.id):
            item = course_base(c)
            item["demo_duration_total_sec"] = round(sum(t.demo_duration_sec for t in c.tasks), 1)
            item["material_progress"] = course_material_progress(c.tasks)
            items.append(item)
        return items

    def course_detail(self, teacher: User, course_id: int) -> Dict[str, Any]:
        """13-09 课程详情：课程信息 + 学习任务（素材状态）。"""
        course = self.access.get_course(course_id, teacher)
        data = course_base(course)
        data["material_progress"] = course_material_progress(course.tasks)
        tasks = []
        for t in course.tasks:
            item = task_base(t)
            item["material_status"] = material_status(t).to_dict()
            latest = None if t.published_demo_id else self.demos.get_latest_by_task(t.id)
            item["latest_check"] = demo_check_to_dict(latest) if latest else None
            tasks.append(item)
        data["tasks"] = tasks
        return data

    def upload_demo(self, teacher: User, task_id: int, file: UploadFile, source: VideoSource) -> Dict[str, Any]:
        """
        上传 / 录制示范视频并进入检测队列（13-10 → 13-11）。

        Raises:
            BusinessException: 已上传素材不可覆盖、已有检测进行中、文件不合法
        """
        task = self.access.get_task(task_id, teacher)
        if task.course.teacher_id != teacher.id:
            raise ForbiddenException("仅负责讲师可上传示范")
        if task.published_demo_id:
            raise BusinessException("该任务示范已上传，不可覆盖", ErrorCode.DEMO_ALREADY_PUBLISHED)
        if self.demos.get_checking_by_task(task_id):
            raise BusinessException("该任务已有示范正在检测，请稍候", ErrorCode.DEMO_CHECK_IN_PROGRESS)
        key = get_storage().save_stream(file.file, f"demos/task_{task_id}", video_suffix(file), settings.upload_max_bytes)
        demo = DemoVideo(
            task_id=task_id, uploader_id=teacher.id, source=source.value,
            status=DemoCheckStatus.CHECKING.value, stage=DemoCheckStage.UPLOAD.value,
            checks={}, video_key=key,
        )
        self.db.add(demo)
        self.db.flush()
        job_queue.enqueue(self.db, JobType.DEMO_CHECK, demo.id)
        self.db.commit()
        job_queue.wake()
        logger.info(f"示范进入检测: demo_id={demo.id}, task_id={task_id}, source={source.value}")
        return demo_check_to_dict(demo)

    def get_demo_check(self, teacher: User, demo_id: int) -> Dict[str, Any]:
        """13-11 / 13-12 检测进度与结果。"""
        demo = self.demos.get(demo_id)
        if demo is None:
            raise NotFoundException("示范记录不存在")
        self.access.get_task(demo.task_id, teacher)
        return demo_check_to_dict(demo)
