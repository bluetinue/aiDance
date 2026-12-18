"""管理端接口：用户、课程、学习任务、参与学员与批量导入（移动端外的前置数据维护）。"""
from typing import Optional

from fastapi import APIRouter, Depends, File, Path, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import Pagination, require_roles
from app.core.enums import UserRole
from app.core.response import ResponseModel
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.admin_schema import (
    CourseCreateRequest,
    CourseUpdateRequest,
    ImportRequest,
    MembersAddRequest,
    TaskCreateRequest,
    TaskUpdateRequest,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.service.admin_service import AdminService

router = APIRouter(prefix="/api/v1/dance/admin", tags=["管理端"])
_admin = require_roles(UserRole.ADMIN)


# ---------------- 用户 ----------------

@router.get("/users", response_model=ResponseModel)
def list_users(
    role: Optional[UserRole] = Query(None, description="角色过滤"),
    keyword: Optional[str] = Query(None, max_length=50),
    page: Pagination = Depends(),
    db: Session = Depends(get_db),
    _: User = Depends(_admin),
) -> ResponseModel:
    """用户列表。"""
    return ResponseModel.success(data=AdminService(db).list_users(role, keyword, page.offset, page.page_size))


@router.post("/users", response_model=ResponseModel, status_code=201)
def create_user(body: UserCreateRequest, db: Session = Depends(get_db), _: User = Depends(_admin)) -> ResponseModel:
    """创建用户。"""
    return ResponseModel.success(data=AdminService(db).create_user(body), message="创建成功")


@router.patch("/users/{user_id}", response_model=ResponseModel)
def update_user(
    body: UserUpdateRequest, user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db), _: User = Depends(_admin),
) -> ResponseModel:
    """部分更新用户（展示名 / 密码 / 角色 / 启停用）。"""
    return ResponseModel.success(data=AdminService(db).update_user(user_id, body), message="更新成功")


@router.delete("/users/{user_id}", response_model=ResponseModel)
def delete_user(user_id: int = Path(..., ge=1), db: Session = Depends(get_db), admin: User = Depends(_admin)) -> ResponseModel:
    """删除用户。"""
    AdminService(db).delete_user(user_id, admin.id)
    return ResponseModel.success(message="删除成功")


# ---------------- 课程 ----------------

@router.get("/courses", response_model=ResponseModel)
def list_courses(
    keyword: Optional[str] = Query(None, max_length=50),
    page: Pagination = Depends(),
    db: Session = Depends(get_db),
    _: User = Depends(_admin),
) -> ResponseModel:
    """课程列表。"""
    return ResponseModel.success(data=AdminService(db).list_courses(keyword, page.offset, page.page_size))


@router.post("/courses", response_model=ResponseModel, status_code=201)
def create_course(body: CourseCreateRequest, db: Session = Depends(get_db), _: User = Depends(_admin)) -> ResponseModel:
    """创建课程。"""
    return ResponseModel.success(data=AdminService(db).create_course(body), message="创建成功")


@router.get("/courses/{course_id}", response_model=ResponseModel)
def get_course(course_id: int = Path(..., ge=1), db: Session = Depends(get_db), _: User = Depends(_admin)) -> ResponseModel:
    """课程详情（含任务与成员）。"""
    return ResponseModel.success(data=AdminService(db).get_course(course_id))


@router.put("/courses/{course_id}", response_model=ResponseModel)
def update_course(
    body: CourseUpdateRequest, course_id: int = Path(..., ge=1),
    db: Session = Depends(get_db), _: User = Depends(_admin),
) -> ResponseModel:
    """更新课程基础信息与负责讲师。"""
    return ResponseModel.success(data=AdminService(db).update_course(course_id, body), message="更新成功")


@router.delete("/courses/{course_id}", response_model=ResponseModel)
def delete_course(course_id: int = Path(..., ge=1), db: Session = Depends(get_db), _: User = Depends(_admin)) -> ResponseModel:
    """删除课程。"""
    AdminService(db).delete_course(course_id)
    return ResponseModel.success(message="删除成功")


@router.put("/courses/{course_id}/cover", response_model=ResponseModel)
def upload_cover(
    course_id: int = Path(..., ge=1), file: UploadFile = File(..., description="封面图片"),
    db: Session = Depends(get_db), _: User = Depends(_admin),
) -> ResponseModel:
    """上传 / 替换课程封面。"""
    return ResponseModel.success(data=AdminService(db).upload_cover(course_id, file), message="上传成功")


# ---------------- 学习任务 ----------------

@router.post("/courses/{course_id}/tasks", response_model=ResponseModel, status_code=201)
def create_task(
    body: TaskCreateRequest, course_id: int = Path(..., ge=1),
    db: Session = Depends(get_db), _: User = Depends(_admin),
) -> ResponseModel:
    """新增学习任务。"""
    return ResponseModel.success(data=AdminService(db).create_task(course_id, body), message="创建成功")


@router.put("/tasks/{task_id}", response_model=ResponseModel)
def update_task(
    body: TaskUpdateRequest, task_id: int = Path(..., ge=1),
    db: Session = Depends(get_db), _: User = Depends(_admin),
) -> ResponseModel:
    """更新学习任务。"""
    return ResponseModel.success(data=AdminService(db).update_task(task_id, body), message="更新成功")


@router.delete("/tasks/{task_id}", response_model=ResponseModel)
def delete_task(task_id: int = Path(..., ge=1), db: Session = Depends(get_db), _: User = Depends(_admin)) -> ResponseModel:
    """删除学习任务。"""
    AdminService(db).delete_task(task_id)
    return ResponseModel.success(message="删除成功")


# ---------------- 参与学员 ----------------

@router.post("/courses/{course_id}/members", response_model=ResponseModel, status_code=201)
def add_members(
    body: MembersAddRequest, course_id: int = Path(..., ge=1),
    db: Session = Depends(get_db), _: User = Depends(_admin),
) -> ResponseModel:
    """批量添加参与学员。"""
    return ResponseModel.success(data=AdminService(db).add_members(course_id, body.student_ids), message="添加成功")


@router.delete("/courses/{course_id}/members/{student_id}", response_model=ResponseModel)
def remove_member(
    course_id: int = Path(..., ge=1), student_id: int = Path(..., ge=1),
    db: Session = Depends(get_db), _: User = Depends(_admin),
) -> ResponseModel:
    """移除参与学员。"""
    AdminService(db).remove_member(course_id, student_id)
    return ResponseModel.success(message="移除成功")


# ---------------- 批量导入 ----------------

@router.post("/imports", response_model=ResponseModel, status_code=201)
def import_data(body: ImportRequest, db: Session = Depends(get_db), _: User = Depends(_admin)) -> ResponseModel:
    """JSON 批量导入用户、课程、任务与成员（单事务）。"""
    return ResponseModel.success(data=AdminService(db).import_data(body), message="导入成功")
