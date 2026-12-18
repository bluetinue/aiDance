"""后台任务与站内消息仓储。"""
from datetime import datetime
from typing import List, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.enums import JobStatus
from app.db.models.job import BackgroundJob, Notification
from app.db.repositories.base_repository import BaseRepository


class BackgroundJobRepository(BaseRepository[BackgroundJob]):
    """数据库任务队列仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(BackgroundJob, db)

    def claim_next(self) -> Optional[BackgroundJob]:
        """
        原子领取一个排队中的任务：先查候选，再带状态条件更新，更新行数为 1 才算领取成功。

        Returns:
            领取到的任务，没有可领取任务时返回 None
        """
        for _ in range(5):
            job_id = self.db.scalar(
                select(BackgroundJob.id)
                .where(BackgroundJob.status == JobStatus.PENDING.value)
                .order_by(BackgroundJob.id)
                .limit(1)
            )
            if job_id is None:
                return None
            result = self.db.execute(
                update(BackgroundJob)
                .where(BackgroundJob.id == job_id, BackgroundJob.status == JobStatus.PENDING.value)
                .values(
                    status=JobStatus.RUNNING.value,
                    attempts=BackgroundJob.attempts + 1,
                    started_at=datetime.now(),
                )
            )
            self.db.commit()
            if result.rowcount == 1:
                return self.db.get(BackgroundJob, job_id)
        return None

    def list_running(self) -> List[BackgroundJob]:
        """处理中的任务（服务重启时用于恢复）。"""
        stmt = select(BackgroundJob).where(BackgroundJob.status == JobStatus.RUNNING.value)
        return list(self.db.scalars(stmt).all())


class NotificationRepository(BaseRepository[Notification]):
    """站内消息仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(Notification, db)

    def list_by_user(self, user_id: int, unread_only: bool, offset: int, limit: int) -> List[Notification]:
        """用户消息列表（按时间倒序）。"""
        stmt = select(Notification).where(Notification.user_id == user_id)
        if unread_only:
            stmt = stmt.where(Notification.is_read.is_(False))
        stmt = stmt.order_by(Notification.id.desc()).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())

    def count_unread(self, user_id: int) -> int:
        """未读数。"""
        stmt = select(func.count()).select_from(Notification).where(
            Notification.user_id == user_id, Notification.is_read.is_(False)
        )
        return int(self.db.scalar(stmt) or 0)

    def mark_all_read(self, user_id: int) -> int:
        """全部标为已读，返回影响行数。"""
        result = self.db.execute(
            update(Notification)
            .where(Notification.user_id == user_id, Notification.is_read.is_(False))
            .values(is_read=True, read_at=datetime.now())
        )
        self.db.commit()
        return int(result.rowcount or 0)
