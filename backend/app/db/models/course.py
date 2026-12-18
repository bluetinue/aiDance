"""伴学课程、课程成员与学习任务模型。"""
from typing import List, Optional

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.models.user import User


class Course(TimestampMixin, Base):
    """伴学课程（管理端维护，移动端只读）。"""

    __tablename__ = "dance_course"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, comment="课程编码，如 C101")
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="课程名称")
    dance_type: Mapped[str] = mapped_column(String(50), nullable=False, comment="课程类型，如 拉丁舞")
    difficulty: Mapped[str] = mapped_column(String(20), nullable=False, comment="难度，如 入门")
    cover_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="封面存储键")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", comment="课程描述")
    teacher_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("dance_user.id", ondelete="SET NULL"), nullable=True, index=True, comment="负责讲师"
    )

    teacher: Mapped[Optional[User]] = relationship(lazy="joined")
    tasks: Mapped[List["LearningTask"]] = relationship(
        back_populates="course",
        order_by="LearningTask.seq",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    members: Mapped[List["CourseMember"]] = relationship(
        back_populates="course", cascade="all, delete-orphan", passive_deletes=True
    )


class CourseMember(TimestampMixin, Base):
    """课程参与学员。"""

    __tablename__ = "dance_course_member"
    __table_args__ = (UniqueConstraint("course_id", "student_id", name="uq_course_member"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    course_id: Mapped[int] = mapped_column(
        ForeignKey("dance_course.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("dance_user.id", ondelete="CASCADE"), nullable=False, index=True
    )

    course: Mapped[Course] = relationship(back_populates="members")
    student: Mapped[User] = relationship(lazy="joined")


class LearningTask(TimestampMixin, Base):
    """学习任务。"""

    __tablename__ = "dance_task"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    course_id: Mapped[int] = mapped_column(
        ForeignKey("dance_course.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="任务序号")
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="任务名称")
    task_type: Mapped[str] = mapped_column(String(50), nullable=False, comment="任务类型，如 基础动作")
    difficulty: Mapped[str] = mapped_column(String(20), nullable=False, comment="难度")
    requirement: Mapped[str] = mapped_column(Text, nullable=False, default="", comment="任务要求")
    demo_duration_sec: Mapped[float] = mapped_column(
        Float, nullable=False, comment="示范时长 (秒)，同时为录制时长上限"
    )
    published_demo_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("dance_demo_video.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
        comment="已发布的示范素材",
    )

    course: Mapped[Course] = relationship(back_populates="tasks")
