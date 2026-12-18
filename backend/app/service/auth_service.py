"""认证服务。"""
import logging
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.config.config import settings
from app.core.enums import UserRole
from app.core.error_code import ErrorCode
from app.core.exceptions import BusinessException
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models.user import User
from app.db.repositories.user_repository import UserRepository
from app.service.serializers import user_to_dict

logger = logging.getLogger(__name__)


class AuthService:
    """登录与管理员初始化。"""

    def __init__(self, db: Session) -> None:
        self.repository = UserRepository(db)

    def login(self, username: str, password: str) -> Dict[str, Any]:
        """
        账号密码登录。

        Args:
            username: 登录名
            password: 密码

        Returns:
            {"access_token", "token_type", "expires_in", "user"}

        Raises:
            BusinessException: 账号或密码错误、账号停用
        """
        user = self.repository.get_by_username(username)
        if user is None or not verify_password(password, user.password_hash):
            logger.warning(f"登录失败: username={username}")
            raise BusinessException("账号或密码错误", ErrorCode.LOGIN_FAILED, http_status=401)
        if not user.is_active:
            raise BusinessException("账号已停用", ErrorCode.FORBIDDEN)
        logger.info(f"用户登录成功: user_id={user.id}")
        return {
            "access_token": create_access_token(user.id, user.role),
            "token_type": "bearer",
            "expires_in": settings.JWT_EXPIRE_MINUTES * 60,
            "user": user_to_dict(user),
        }

    def bootstrap_admin(self) -> None:
        """按环境变量创建首个管理员（已存在则跳过）。"""
        username = settings.BOOTSTRAP_ADMIN_USERNAME.strip()
        password = settings.BOOTSTRAP_ADMIN_PASSWORD.get_secret_value()
        if not username or not password:
            return
        if self.repository.get_by_username(username) is not None:
            return
        self.repository.create(User(
            username=username,
            password_hash=hash_password(password),
            display_name="平台管理员",
            role=UserRole.ADMIN.value,
            is_active=True,
        ))
        logger.info(f"已创建初始管理员: username={username}")
