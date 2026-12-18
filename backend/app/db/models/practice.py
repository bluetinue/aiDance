"""学员练习提交与评估报告模型。"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class PracticeSubmission(TimestampMixin, Base):
    """学员练习提交（13-06 处理进度）。"""

    __tablename__ = "dance_practice_submission"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("dance_task.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("dance_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    demo_video_id: Mapped[int] = mapped_column(
        ForeignKey("dance_demo_video.id"), nullable=False, comment="比对用的示范素材"
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False, comment="来源：record / upload")
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True, comment="处理状态")
    stage: Mapped[str] = mapped_column(String(20), nullable=False, comment="当前处理阶段")
    failure_reason: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, comment="失败原因")
    video_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="练习视频存储键")
    session_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="现场录制会话 ID")
    preview: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True, comment="13-05 预览指标快照")
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="处理完成时间")


class EvaluationReport(TimestampMixin, Base):
    """AI 改进报告（13-07）。"""

    __tablename__ = "dance_evaluation_report"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[int] = mapped_column(
        ForeignKey("dance_practice_submission.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    task_id: Mapped[int] = mapped_column(
        ForeignKey("dance_task.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("dance_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    total_score: Mapped[float] = mapped_column(Float, nullable=False, comment="正式总分（一位小数）")
    accuracy_score: Mapped[float] = mapped_column(Float, nullable=False, comment="动作准确度")
    rhythm_score: Mapped[float] = mapped_column(Float, nullable=False, comment="节奏同步")
    extension_score: Mapped[float] = mapped_column(Float, nullable=False, comment="肢体舒展")
    stability_score: Mapped[float] = mapped_column(Float, nullable=False, comment="重心稳定")
    completion_ratio: Mapped[float] = mapped_column(Float, nullable=False, comment="有效动作完成度 0~1")
    sample_frames: Mapped[int] = mapped_column(Integer, nullable=False, comment="采样帧数")
    dimensions: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False, comment="分项得分/权重/评语")
    problems: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False, comment="问题动作明细")
    suggestions: Mapped[List[str]] = mapped_column(JSON, nullable=False, comment="改进建议")
    engine: Mapped[str] = mapped_column(String(10), nullable=False, comment="评分引擎 2d / 3d")
