"""ORM 对象 → 接口字典的序列化工具。"""
from datetime import datetime
from typing import Any, Dict, Optional

from app.core.enums import UserRole
from app.db.models.course import Course, LearningTask
from app.db.models.user import User
from app.storage.file_storage import get_storage


def fmt_dt(value: Optional[datetime]) -> Optional[str]:
    """时间格式化为 YYYY-MM-DD HH:MM:SS。"""
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else None


def user_to_dict(user: User) -> Dict[str, Any]:
    """用户信息（不含密码）。"""
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": UserRole(user.role).to_dict(),
        "is_active": user.is_active,
        "created_at": fmt_dt(user.created_at),
    }


def course_base(course: Course) -> Dict[str, Any]:
    """课程基础信息（13-01 / 13-08 卡片与 13-02 / 13-09 课程信息 tab 共用）。"""
    return {
        "id": course.id,
        "code": course.code,
        "name": course.name,
        "dance_type": course.dance_type,
        "difficulty": course.difficulty,
        "cover_url": get_storage().url(course.cover_key),
        "description": course.description,
        "teacher": (
            {"id": course.teacher.id, "display_name": course.teacher.display_name} if course.teacher else None
        ),
        "task_count": len(course.tasks),
    }


def task_base(task: LearningTask) -> Dict[str, Any]:
    """任务基础信息（不含建议时长，示范时长作为业务参数返回）。"""
    return {
        "id": task.id,
        "course_id": task.course_id,
        "seq": task.seq,
        "name": task.name,
        "task_type": task.task_type,
        "difficulty": task.difficulty,
        "requirement": task.requirement,
        "demo_duration_sec": task.demo_duration_sec,
        "has_demo": task.published_demo_id is not None,
    }
