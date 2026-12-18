"""接口公共依赖：当前用户与角色鉴权。"""
from typing import Callable, Optional

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.security import decode_access_token
from app.db.models.user import User
from app.db.repositories.user_repository import UserRepository
from app.db.session import get_db

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """
    解析 Bearer 令牌并返回当前用户。

    Raises:
        UnauthorizedException: 未携带令牌、令牌无效或用户被禁用
    """
    if credentials is None or not credentials.credentials:
        raise UnauthorizedException()
    payload = decode_access_token(credentials.credentials)
    try:
        user_id = int(payload.get("sub", 0))
    except (TypeError, ValueError) as exc:
        raise UnauthorizedException("登录凭证无效") from exc
    user = UserRepository(db).get(user_id)
    if user is None or not user.is_active:
        raise UnauthorizedException("账号不存在或已停用")
    return user


def require_roles(*roles: UserRole) -> Callable[..., User]:
    """
    生成角色校验依赖。

    Args:
        *roles: 允许访问的角色

    Returns:
        FastAPI 依赖函数
    """
    allowed = {r.value for r in roles}

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise ForbiddenException("当前角色无权访问该接口")
        return user

    return _checker


class Pagination:
    """分页参数。"""

    def __init__(
        self,
        page: int = Query(1, ge=1, description="页码"),
        page_size: int = Query(20, ge=1, le=200, description="每页条数"),
    ) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        """偏移量。"""
        return (self.page - 1) * self.page_size
