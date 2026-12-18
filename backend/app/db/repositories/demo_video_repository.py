"""示范素材仓储。"""
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import DemoCheckStatus
from app.db.models.demo_video import DemoVideo
from app.db.repositories.base_repository import BaseRepository


class DemoVideoRepository(BaseRepository[DemoVideo]):
    """示范素材仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(DemoVideo, db)

    def get_checking_by_task(self, task_id: int) -> Optional[DemoVideo]:
        """任务下正在检测中的示范。"""
        stmt = select(DemoVideo).where(
            DemoVideo.task_id == task_id, DemoVideo.status == DemoCheckStatus.CHECKING.value
        )
        return self.db.scalars(stmt).first()

    def get_latest_by_task(self, task_id: int) -> Optional[DemoVideo]:
        """任务下最近一次上传的示范（用于讲师查看最近检测结果）。"""
        stmt = select(DemoVideo).where(DemoVideo.task_id == task_id).order_by(DemoVideo.id.desc()).limit(1)
        return self.db.scalars(stmt).first()
