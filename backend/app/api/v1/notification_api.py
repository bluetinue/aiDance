"""站内消息接口。"""
from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.deps import Pagination, get_current_user
from app.core.response import ResponseModel
from app.db.models.user import User
from app.db.session import get_db
from app.service.notification_service import NotificationService

router = APIRouter(prefix="/api/v1/dance/notifications", tags=["站内消息"])


@router.get("", response_model=ResponseModel)
def list_notifications(
    unread_only: bool = Query(False), page: Pagination = Depends(),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> ResponseModel:
    """消息列表。"""
    return ResponseModel.success(data=NotificationService(db).list(user.id, unread_only, page.offset, page.page_size))


@router.get("/unread-count", response_model=ResponseModel)
def unread_count(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> ResponseModel:
    """未读数。"""
    return ResponseModel.success(data={"unread": NotificationService(db).unread_count(user.id)})


@router.patch("/read-all", response_model=ResponseModel)
def read_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> ResponseModel:
    """全部标为已读。"""
    return ResponseModel.success(data={"updated": NotificationService(db).mark_all_read(user.id)})


@router.patch("/{notification_id}/read", response_model=ResponseModel)
def read_one(
    notification_id: int = Path(..., ge=1), db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> ResponseModel:
    """标记单条已读。"""
    NotificationService(db).mark_read(user.id, notification_id)
    return ResponseModel.success()
