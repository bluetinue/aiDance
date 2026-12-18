"""密码哈希与 JWT 令牌。"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import bcrypt
import jwt

from app.config.config import settings
from app.core.error_code import ErrorCode
from app.core.exceptions import UnauthorizedException


def hash_password(password: str) -> str:
    """
    生成密码哈希。

    Args:
        password: 明文密码

    Returns:
        bcrypt 哈希字符串
    """
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """
    校验密码。

    Args:
        password: 明文密码
        password_hash: 已存储的哈希

    Returns:
        是否匹配
    """
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, role: str) -> str:
    """
    签发访问令牌。

    Args:
        user_id: 用户 ID
        role: 用户角色

    Returns:
        JWT 字符串
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES),
    }
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY.get_secret_value(), algorithm=settings.JWT_ALGORITHM
    )


def decode_access_token(token: str) -> Dict[str, Any]:
    """
    解析并校验访问令牌。

    Args:
        token: JWT 字符串

    Returns:
        令牌载荷

    Raises:
        UnauthorizedException: 令牌过期或无效
    """
    try:
        return jwt.decode(
            token,
            settings.JWT_SECRET_KEY.get_secret_value(),
            algorithms=[settings.JWT_ALGORITHM],
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedException("登录已过期，请重新登录", ErrorCode.TOKEN_INVALID) from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedException("登录凭证无效", ErrorCode.TOKEN_INVALID) from exc
