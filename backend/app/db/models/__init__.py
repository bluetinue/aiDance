"""ORM 模型汇总（Alembic autogenerate 通过此处发现全部表）。"""
from app.db.models.course import Course, CourseMember, LearningTask
from app.db.models.demo_video import DemoVideo
from app.db.models.job import BackgroundJob, Notification
from app.db.models.practice import EvaluationReport, PracticeSubmission
from app.db.models.user import User

__all__ = [
    "BackgroundJob",
    "Course",
    "CourseMember",
    "DemoVideo",
    "EvaluationReport",
    "LearningTask",
    "Notification",
    "PracticeSubmission",
    "User",
]
