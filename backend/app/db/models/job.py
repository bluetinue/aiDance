"""后台任务与站内消息模型。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class BackgroundJob(TimestampMixin, Base):
    """数据库任务队列。"""

    __tablename__ = "dance_background_job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(30), nullable=False, comment="任务类型")
    ref_id: Mapped[int] = mapped_column(Integer, nullable=False, comment="关联业务 ID")
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True, comment="任务状态")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="已执行次数")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="最近一次异常")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Notification(TimestampMixin, Base):
    """站内消息。"""

    __tablename__ = "dance_notification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("dance_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    biz_type: Mapped[str] = mapped_column(String(30), nullable=False, comment="业务类型")
    biz_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联业务 ID")
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    content: Mapped[str] = mapped_column(String(500), nullable=False)
    link: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="客户端跳转标识")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
