"""管理端请求模型：用户、课程、任务、成员与批量导入。"""
import re
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.enums import UserRole

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]{3,50}$")
_COURSE_CODE_RE = r"^[A-Za-z0-9_-]{2,32}$"


def _check_password(value: str) -> str:
    """密码强度：至少 8 位，同时包含字母和数字。"""
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("密码必须同时包含字母和数字")
    return value


class UserCreateRequest(BaseModel):
    """创建用户。"""

    username: str = Field(..., description="登录名，3~50 位字母数字下划线连字符")
    password: str = Field(..., min_length=8, max_length=64, description="初始密码")
    display_name: str = Field(..., min_length=1, max_length=50, description="展示名")
    role: UserRole = Field(..., description="角色")

    @field_validator("username")
    @classmethod
    def _validate_username(cls, v: str) -> str:
        if not _USERNAME_RE.match(v):
            raise ValueError("用户名只能包含字母数字下划线连字符，长度 3~50")
        return v

    @field_validator("password")
    @classmethod
    def _validate_password(cls, v: str) -> str:
        return _check_password(v)


class UserUpdateRequest(BaseModel):
    """部分更新用户。"""

    display_name: Optional[str] = Field(None, min_length=1, max_length=50)
    password: Optional[str] = Field(None, min_length=8, max_length=64)
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None

    @field_validator("password")
    @classmethod
    def _validate_password(cls, v: Optional[str]) -> Optional[str]:
        return _check_password(v) if v is not None else v


class CourseCreateRequest(BaseModel):
    """创建课程。"""

    code: str = Field(..., pattern=_COURSE_CODE_RE, description="课程编码，如 C101")
    name: str = Field(..., min_length=1, max_length=100)
    dance_type: str = Field(..., min_length=1, max_length=50, description="课程类型")
    difficulty: str = Field(..., min_length=1, max_length=20, description="难度")
    description: str = Field("", max_length=5000)
    teacher_id: Optional[int] = Field(None, ge=1, description="负责讲师 ID")


class CourseUpdateRequest(BaseModel):
    """完整更新课程基础信息。"""

    name: str = Field(..., min_length=1, max_length=100)
    dance_type: str = Field(..., min_length=1, max_length=50)
    difficulty: str = Field(..., min_length=1, max_length=20)
    description: str = Field("", max_length=5000)
    teacher_id: Optional[int] = Field(None, ge=1)


class TaskCreateRequest(BaseModel):
    """创建学习任务。"""

    name: str = Field(..., min_length=1, max_length=100)
    task_type: str = Field(..., min_length=1, max_length=50, description="任务类型")
    difficulty: str = Field(..., min_length=1, max_length=20)
    requirement: str = Field("", max_length=2000, description="任务要求")
    demo_duration_sec: float = Field(..., gt=0, le=600, description="示范时长（秒）")
    seq: Optional[int] = Field(None, ge=1, description="任务序号，留空自动追加")


class TaskUpdateRequest(BaseModel):
    """完整更新学习任务。"""

    name: str = Field(..., min_length=1, max_length=100)
    task_type: str = Field(..., min_length=1, max_length=50)
    difficulty: str = Field(..., min_length=1, max_length=20)
    requirement: str = Field("", max_length=2000)
    demo_duration_sec: float = Field(..., gt=0, le=600)
    seq: int = Field(..., ge=1)


class MembersAddRequest(BaseModel):
    """批量添加参与学员。"""

    student_ids: List[int] = Field(..., min_length=1, max_length=500)


class ImportUser(UserCreateRequest):
    """导入用户（已存在的登录名会跳过）。"""


class ImportTask(TaskCreateRequest):
    """导入任务（按 seq 匹配已有任务，存在则更新）。"""

    seq: int = Field(..., ge=1)


class ImportCourse(BaseModel):
    """导入课程（按 code 匹配，存在则更新基础信息）。"""

    code: str = Field(..., pattern=_COURSE_CODE_RE)
    name: str = Field(..., min_length=1, max_length=100)
    dance_type: str = Field(..., min_length=1, max_length=50)
    difficulty: str = Field(..., min_length=1, max_length=20)
    description: str = Field("", max_length=5000)
    teacher_username: Optional[str] = Field(None, description="负责讲师登录名")
    student_usernames: List[str] = Field(default_factory=list, description="参与学员登录名")
    tasks: List[ImportTask] = Field(default_factory=list)


class ImportRequest(BaseModel):
    """JSON 批量导入：用户、课程、任务与成员一次导入。"""

    users: List[ImportUser] = Field(default_factory=list)
    courses: List[ImportCourse] = Field(default_factory=list)
