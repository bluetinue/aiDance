"""讲师与学员共用接口：查看示范、示范骨架、录前检测。"""
from fastapi import APIRouter, Depends, File, Path, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.enums import UserRole
from app.core.response import ResponseModel
from app.db.models.user import User
from app.db.session import get_db
from app.service.demo_view_service import DemoViewService, check_capture_frame

router = APIRouter(prefix="/api/v1/dance", tags=["示范与录前检测"])
_member = require_roles(UserRole.TEACHER, UserRole.STUDENT, UserRole.ADMIN)


@router.get("/tasks/{task_id}/demo", response_model=ResponseModel)
def get_demo(task_id: int = Path(..., ge=1), db: Session = Depends(get_db), user: User = Depends(_member)) -> ResponseModel:
    """查看示范：浮层播放器信息（13-02 / 13-09）。"""
    return ResponseModel.success(data=DemoViewService(db).get_demo(user, task_id))


@router.get("/tasks/{task_id}/demo/skeleton", response_model=ResponseModel)
def get_skeleton(task_id: int = Path(..., ge=1), db: Session = Depends(get_db), user: User = Depends(_member)) -> ResponseModel:
    """标准舞者骨架（13-03 / 13-04 示范跟练图层）。"""
    return ResponseModel.success(data=DemoViewService(db).get_skeleton(user, task_id))


@router.post("/capture-checks", response_model=ResponseModel)
async def capture_check(
    file: UploadFile = File(..., description="取景画面 JPEG"), _: User = Depends(_member)
) -> ResponseModel:
    """录前检测（13-03 / 13-10）：光线、动作出镜、全身入镜。"""
    return ResponseModel.success(data=await check_capture_frame(await file.read()))
