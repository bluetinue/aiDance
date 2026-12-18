"""用户仓储。"""
from typing import List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.user import User
from app.db.repositories.base_repository import BaseRepository


class UserRepository(BaseRepository[User]):
    """用户仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(User, db)

    def get_by_username(self, username: str) -> Optional[User]:
        """根据登录名查询。"""
        return self.db.scalar(select(User).where(User.username == username))

    def list_by_usernames(self, usernames: Sequence[str]) -> List[User]:
        """根据登录名批量查询。"""
        if not usernames:
            return []
        return list(self.db.scalars(select(User).where(User.username.in_(list(usernames)))).all())

    def search(self, role: Optional[str], keyword: Optional[str], offset: int, limit: int) -> List[User]:
        """
        按角色与关键字查询用户。

        Args:
            role: 角色过滤
            keyword: 登录名 / 展示名模糊匹配
            offset: 偏移量
            limit: 条数上限

        Returns:
            用户列表
        """
        stmt = select(User)
        if role:
            stmt = stmt.where(User.role == role)
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(User.username.like(like) | User.display_name.like(like))
        stmt = stmt.order_by(User.id).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())
