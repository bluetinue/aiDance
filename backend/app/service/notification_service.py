"""站内消息服务。"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.enums import NotificationType
from app.core.exceptions import NotFoundException
from app.db.models.job import Notification
from app.db.repositories.job_repository import NotificationRepository
from app.service.serializers import fmt_dt


def _to_dict(n: Notification) -> Dict[str, Any]:
    return {
        "id": n.id,
        "biz_type": NotificationType(n.biz_type).to_dict(),
        "biz_id": n.biz_id,
        "title": n.title,
        "content": n.content,
        "link": n.link,
        "is_read": n.is_read,
        "created_at": fmt_dt(n.created_at),
    }


class NotificationService:
    """站内消息：写入、列表、未读数、标为已读。"""

    def __init__(self, db: Session) -> None:
        self.repository = NotificationRepository(db)

    def notify(
        self,
        user_id: int,
        biz_type: NotificationType,
        title: str,
        content: str,
        biz_id: Optional[int] = None,
        link: Optional[str] = None,
        commit: bool = True,
    ) -> None:
        """写入一条站内消息。"""
        self.repository.create(
            Notification(user_id=user_id, biz_type=biz_type.value, biz_id=biz_id,
                         title=title, content=content, link=link, is_read=False),
            commit=commit,
        )

    def list(self, user_id: int, unread_only: bool, offset: int, limit: int) -> List[Dict[str, Any]]:
        """消息列表。"""
        return [_to_dict(n) for n in self.repository.list_by_user(user_id, unread_only, offset, limit)]

    def unread_count(self, user_id: int) -> int:
        """未读数。"""
        return self.repository.count_unread(user_id)

    def mark_read(self, user_id: int, notification_id: int) -> None:
        """
        标记单条已读。

        Raises:
            NotFoundException: 消息不存在或不属于当前用户
        """
        n = self.repository.get(notification_id)
        if n is None or n.user_id != user_id:
            raise NotFoundException("消息不存在")
        if not n.is_read:
            self.repository.update(n, {"is_read": True, "read_at": datetime.now()})

    def mark_all_read(self, user_id: int) -> int:
        """全部标为已读。"""
        return self.repository.mark_all_read(user_id)
