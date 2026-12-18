"""讲师侧接口（13-08 ~ 13-12）。"""
from fastapi import APIRouter, Depends, File, Form, Path, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.enums import UserRole, VideoSource
from app.core.response import ResponseModel
from app.db.models.user import User
from app.db.session import get_db
from app.service.teacher_service import TeacherService

router = APIRouter(prefix="/api/v1/dance/teacher", tags=["讲师端"])
_teacher = require_roles(UserRole.TEACHER)


@router.get("/courses", response_model=ResponseModel)
def list_courses(db: Session = Depends(get_db), teacher: User = Depends(_teacher)) -> ResponseModel:
    """13-08 我负责的伴学课程。"""
    return ResponseModel.success(data=TeacherService(db).list_courses(teacher))


@router.get("/courses/{course_id}", response_model=ResponseModel)
def course_detail(
    course_id: int = Path(..., ge=1), db: Session = Depends(get_db), teacher: User = Depends(_teacher)
) -> ResponseModel:
    """13-09 伴学课程详情（课程信息 / 学习任务）。"""
    return ResponseModel.success(data=TeacherService(db).course_detail(teacher, course_id))


@router.post("/tasks/{task_id}/demo-videos", response_model=ResponseModel, status_code=201)
def upload_demo(
    task_id: int = Path(..., ge=1),
    file: UploadFile = File(..., description="示范视频"),
    source: VideoSource = Form(VideoSource.UPLOAD, description="record=现场录制 / upload=本地上传"),
    db: Session = Depends(get_db),
    teacher: User = Depends(_teacher),
) -> ResponseModel:
    """13-10 录制结束或上传本地视频，进入 13-11 视频检测。"""
    data = TeacherService(db).upload_demo(teacher, task_id, file, source)
    return ResponseModel.success(data=data, message="已提交检测")


@router.get("/demo-videos/{demo_id}", response_model=ResponseModel)
def demo_check(
    demo_id: int = Path(..., ge=1), db: Session = Depends(get_db), teacher: User = Depends(_teacher)
) -> ResponseModel:
    """13-11 检测进度 / 13-12 上传成功结果。"""
    return ResponseModel.success(data=TeacherService(db).get_demo_check(teacher, demo_id))
