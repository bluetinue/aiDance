"""讲师示范素材模型。"""
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class DemoVideo(TimestampMixin, Base):
    """讲师示范视频及其系统检测结果。"""

    __tablename__ = "dance_demo_video"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("dance_task.id", ondelete="CASCADE"), nullable=False, index=True
    )
    uploader_id: Mapped[int] = mapped_column(ForeignKey("dance_user.id"), nullable=False, comment="上传讲师")
    source: Mapped[str] = mapped_column(String(20), nullable=False, comment="来源：record / upload")
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True, comment="检测状态")
    stage: Mapped[str] = mapped_column(String(20), nullable=False, comment="当前检测阶段")
    failure_reason: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, comment="不合格原因")
    failure_detail: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="不合格说明")
    checks: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict, comment="各项检测结论")
    video_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="视频存储键")
    template_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="标准骨架模板存储键")
    duration_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="视频时长 (秒)")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="发布时间")
