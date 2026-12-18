"""认证接口。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.response import ResponseModel
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.auth_schema import LoginRequest
from app.service.auth_service import AuthService
from app.service.serializers import user_to_dict

router = APIRouter(prefix="/api/v1/dance/auth", tags=["认证"])


@router.post("/login", response_model=ResponseModel)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> ResponseModel:
    """账号密码登录，返回 Bearer 令牌。"""
    return ResponseModel.success(data=AuthService(db).login(body.username, body.password), message="登录成功")


@router.get("/me", response_model=ResponseModel)
def me(user: User = Depends(get_current_user)) -> ResponseModel:
    """当前登录用户信息。"""
    return ResponseModel.success(data=user_to_dict(user))
