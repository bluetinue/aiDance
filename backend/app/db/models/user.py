"""用户模型。"""
from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class User(TimestampMixin, Base):
    """用户（管理员 / 讲师 / 学员）。"""

    __tablename__ = "dance_user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, comment="登录名")
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False, comment="密码哈希")
    display_name: Mapped[str] = mapped_column(String(50), nullable=False, comment="展示名")
    role: Mapped[str] = mapped_column(String(20), nullable=False, index=True, comment="角色")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")
