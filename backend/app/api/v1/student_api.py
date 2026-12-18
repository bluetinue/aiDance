"""学员侧接口（13-01 ~ 13-07）。"""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.enums import StudentCourseStatus, UserRole, VideoSource
from app.core.response import ResponseModel
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.practice_schema import PracticeSessionCreateRequest
from app.service.practice_session_service import session_manager
from app.service.student_service import StudentService

router = APIRouter(prefix="/api/v1/dance/student", tags=["学员端"])
_student = require_roles(UserRole.STUDENT)


@router.get("/courses", response_model=ResponseModel)
def list_courses(
    status: Optional[StudentCourseStatus] = Query(None, description="按课程状态过滤，04-03 待办传 not_started / learning"),
    db: Session = Depends(get_db),
    student: User = Depends(_student),
) -> ResponseModel:
    """13-01 我的伴学课程。"""
    return ResponseModel.success(data=StudentService(db).list_courses(student, status))


@router.get("/courses/{course_id}", response_model=ResponseModel)
def course_detail(
    course_id: int = Path(..., ge=1), db: Session = Depends(get_db), student: User = Depends(_student)
) -> ResponseModel:
    """13-02 课程详情（课程信息 / 学习任务）。"""
    return ResponseModel.success(data=StudentService(db).course_detail(student, course_id))


# ---------------- 实时练习（13-04 / 13-05） ----------------

@router.post("/practice-sessions", response_model=ResponseModel, status_code=201)
def create_session(
    body: PracticeSessionCreateRequest, db: Session = Depends(get_db), student: User = Depends(_student)
) -> ResponseModel:
    """13-03 倒计时结束，创建实时练习会话。"""
    return ResponseModel.success(data=session_manager.create(db, student, body.task_id, body.aspect))


@router.post("/practice-sessions/{session_id}/frames", response_model=ResponseModel)
async def practice_frame(
    session_id: str = Path(..., min_length=8, max_length=64),
    file: UploadFile = File(..., description="摄像头抽帧 JPEG"),
    t: float = Form(..., ge=0, description="自录制开始的秒数"),
    student: User = Depends(_student),
) -> ResponseModel:
    """13-04 逐帧实时比对：骨架分级、四项即时指标与单条纠错消息。"""
    data = await file.read()
    return ResponseModel.success(data=await session_manager.process_frame(session_id, student, data, t))


@router.get("/practice-sessions/{session_id}/summary", response_model=ResponseModel)
def practice_summary(
    session_id: str = Path(..., min_length=8, max_length=64), student: User = Depends(_student)
) -> ResponseModel:
    """13-05 录制期间指标摘要与初步总体评分。"""
    return ResponseModel.success(data=session_manager.summary(session_id, student))


# ---------------- 提交与处理进度（13-06） ----------------

@router.post("/tasks/{task_id}/submissions", response_model=ResponseModel, status_code=201)
def create_submission(
    task_id: int = Path(..., ge=1),
    file: UploadFile = File(..., description="练习视频"),
    source: VideoSource = Form(..., description="record=现场录制 / upload=本地上传"),
    session_id: Optional[str] = Form(None, max_length=64, description="现场录制的实时会话 ID"),
    db: Session = Depends(get_db),
    student: User = Depends(_student),
) -> ResponseModel:
    """提交练习视频，进入 13-06 提交处理中。"""
    data = StudentService(db).create_submission(student, task_id, file, source, session_id)
    return ResponseModel.success(data=data, message="提交成功")


@router.get("/submissions/{submission_id}", response_model=ResponseModel)
def get_submission(
    submission_id: int = Path(..., ge=1), db: Session = Depends(get_db), student: User = Depends(_student)
) -> ResponseModel:
    """13-06 处理进度。"""
    return ResponseModel.success(data=StudentService(db).get_submission(student, submission_id))


@router.post("/submissions/{submission_id}/retry", response_model=ResponseModel)
def retry_submission(
    submission_id: int = Path(..., ge=1), db: Session = Depends(get_db), student: User = Depends(_student)
) -> ResponseModel:
    """现场录制失败后重试（从上传阶段重新分析）。"""
    return ResponseModel.success(data=StudentService(db).retry_submission(student, submission_id), message="已重新提交")


# ---------------- 改进报告（13-07） ----------------

@router.get("/tasks/{task_id}/report", response_model=ResponseModel)
def task_report(
    task_id: int = Path(..., ge=1), db: Session = Depends(get_db), student: User = Depends(_student)
) -> ResponseModel:
    """13-02「查看报告」→ 13-07 改进报告。"""
    return ResponseModel.success(data=StudentService(db).get_report_by_task(student, task_id))


@router.get("/reports/{report_id}", response_model=ResponseModel)
def get_report(
    report_id: int = Path(..., ge=1), db: Session = Depends(get_db), student: User = Depends(_student)
) -> ResponseModel:
    """按报告 ID 查看（站内消息跳转）。"""
    return ResponseModel.success(data=StudentService(db).get_report(student, report_id))
