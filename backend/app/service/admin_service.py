"""管理端服务：用户、课程、任务、成员维护与 JSON 批量导入。"""
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config.config import settings
from app.core.enums import UserRole
from app.core.error_code import ErrorCode
from app.core.exceptions import BusinessException, NotFoundException
from app.core.security import hash_password
from app.db.models.course import Course, CourseMember, LearningTask
from app.db.models.user import User
from app.db.repositories.course_repository import (
    CourseMemberRepository,
    CourseRepository,
    LearningTaskRepository,
)
from app.db.repositories.user_repository import UserRepository
from app.schemas.admin_schema import (
    CourseCreateRequest,
    CourseUpdateRequest,
    ImportRequest,
    TaskCreateRequest,
    TaskUpdateRequest,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.service.serializers import course_base, task_base, user_to_dict
from app.storage.file_storage import get_storage

logger = logging.getLogger(__name__)

COVER_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


class AdminService:
    """管理端业务。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.courses = CourseRepository(db)
        self.members = CourseMemberRepository(db)
        self.tasks = LearningTaskRepository(db)

    # ---------------- 用户 ----------------

    def list_users(self, role: Optional[UserRole], keyword: Optional[str], offset: int, limit: int) -> List[Dict[str, Any]]:
        """用户列表。"""
        return [user_to_dict(u) for u in self.users.search(role.value if role else None, keyword, offset, limit)]

    def create_user(self, req: UserCreateRequest) -> Dict[str, Any]:
        """
        创建用户。

        Raises:
            BusinessException: 登录名已存在
        """
        if self.users.get_by_username(req.username):
            raise BusinessException("登录名已存在", ErrorCode.CONFLICT)
        user = self.users.create(User(
            username=req.username,
            password_hash=hash_password(req.password),
            display_name=req.display_name,
            role=req.role.value,
            is_active=True,
        ))
        logger.info(f"创建用户: user_id={user.id}, role={user.role}")
        return user_to_dict(user)

    def update_user(self, user_id: int, req: UserUpdateRequest) -> Dict[str, Any]:
        """部分更新用户。"""
        user = self._get_user(user_id)
        values: Dict[str, Any] = {}
        if req.display_name is not None:
            values["display_name"] = req.display_name
        if req.password is not None:
            values["password_hash"] = hash_password(req.password)
        if req.role is not None:
            values["role"] = req.role.value
        if req.is_active is not None:
            values["is_active"] = req.is_active
        return user_to_dict(self.users.update(user, values))

    def delete_user(self, user_id: int, operator_id: int) -> None:
        """
        删除用户。

        Raises:
            BusinessException: 删除自己，或用户仍有关联数据
        """
        if user_id == operator_id:
            raise BusinessException("不能删除当前登录账号", ErrorCode.BAD_REQUEST)
        user = self._get_user(user_id)
        try:
            self.users.delete(user)
        except IntegrityError as exc:
            self.db.rollback()
            raise BusinessException("该用户已有示范或练习记录，请改为停用", ErrorCode.CONFLICT) from exc

    def _get_user(self, user_id: int) -> User:
        user = self.users.get(user_id)
        if user is None:
            raise NotFoundException("用户不存在")
        return user

    def _ensure_role(self, user_id: Optional[int], role: UserRole) -> Optional[User]:
        """校验用户存在且为指定角色。"""
        if user_id is None:
            return None
        user = self._get_user(user_id)
        if user.role != role.value:
            raise BusinessException(f"用户 {user.username} 不是{role.label}", ErrorCode.BAD_REQUEST)
        return user

    # ---------------- 课程 ----------------

    def list_courses(self, keyword: Optional[str], offset: int, limit: int) -> List[Dict[str, Any]]:
        """课程列表。"""
        result = []
        for c in self.courses.list_all(keyword, offset, limit):
            item = course_base(c)
            item["member_count"] = self.members.count(course_id=c.id)
            item["published_task_count"] = sum(1 for t in c.tasks if t.published_demo_id)
            result.append(item)
        return result

    def get_course(self, course_id: int) -> Dict[str, Any]:
        """课程详情（含任务与成员）。"""
        course = self._get_course(course_id)
        data = course_base(course)
        data["tasks"] = [task_base(t) for t in course.tasks]
        data["members"] = [user_to_dict(m.student) for m in self.members.list_by_course(course_id)]
        return data

    def create_course(self, req: CourseCreateRequest) -> Dict[str, Any]:
        """
        创建课程。

        Raises:
            BusinessException: 课程编码重复或讲师无效
        """
        if self.courses.get_by_code(req.code):
            raise BusinessException("课程编码已存在", ErrorCode.CONFLICT)
        self._ensure_role(req.teacher_id, UserRole.TEACHER)
        course = self.courses.create(Course(**req.model_dump()))
        logger.info(f"创建课程: course_id={course.id}, code={course.code}")
        return self.get_course(course.id)

    def update_course(self, course_id: int, req: CourseUpdateRequest) -> Dict[str, Any]:
        """更新课程基础信息（含负责讲师）。"""
        course = self._get_course(course_id)
        self._ensure_role(req.teacher_id, UserRole.TEACHER)
        self.courses.update(course, req.model_dump())
        return self.get_course(course_id)

    def delete_course(self, course_id: int) -> None:
        """删除课程（级联删除任务、成员、示范与练习记录）。"""
        course = self._get_course(course_id)
        cover = course.cover_key
        self.courses.delete(course)
        get_storage().delete(cover)
        logger.info(f"删除课程: course_id={course_id}")

    def upload_cover(self, course_id: int, file: UploadFile) -> Dict[str, Any]:
        """
        上传课程封面。

        Raises:
            BusinessException: 文件类型不支持或超过大小上限
        """
        course = self._get_course(course_id)
        suffix = os.path.splitext(file.filename or "")[1].lower()
        if suffix not in COVER_SUFFIXES:
            raise BusinessException("封面仅支持 jpg / png / webp", ErrorCode.UNSUPPORTED_FILE_TYPE)
        storage = get_storage()
        key = storage.save_stream(file.file, "covers", suffix, settings.COVER_MAX_MB * 1024 * 1024)
        old = course.cover_key
        self.courses.update(course, {"cover_key": key})
        storage.delete(old)
        return {"cover_url": storage.url(key)}

    def _get_course(self, course_id: int) -> Course:
        course = self.courses.get_with_tasks(course_id)
        if course is None:
            raise NotFoundException("课程不存在")
        return course

    # ---------------- 任务 ----------------

    def create_task(self, course_id: int, req: TaskCreateRequest) -> Dict[str, Any]:
        """新增学习任务。"""
        self._get_course(course_id)
        values = req.model_dump()
        values["seq"] = values["seq"] or self.tasks.next_seq(course_id)
        task = self.tasks.create(LearningTask(course_id=course_id, **values))
        return task_base(task)

    def update_task(self, task_id: int, req: TaskUpdateRequest) -> Dict[str, Any]:
        """更新学习任务。"""
        task = self._get_task(task_id)
        return task_base(self.tasks.update(task, req.model_dump()))

    def delete_task(self, task_id: int) -> None:
        """删除学习任务（级联删除示范与练习记录）。"""
        self.tasks.delete(self._get_task(task_id))

    def _get_task(self, task_id: int) -> LearningTask:
        task = self.tasks.get(task_id)
        if task is None:
            raise NotFoundException("学习任务不存在")
        return task

    # ---------------- 成员 ----------------

    def add_members(self, course_id: int, student_ids: List[int]) -> Dict[str, Any]:
        """
        批量添加参与学员（已在课程中的自动跳过）。

        Returns:
            {"added", "skipped"}
        """
        self._get_course(course_id)
        ids = list(dict.fromkeys(student_ids))
        students = self.users.get_many(ids)
        found = {u.id: u for u in students}
        missing = [i for i in ids if i not in found]
        if missing:
            raise NotFoundException(f"学员不存在: {missing}")
        not_student = [u.username for u in students if u.role != UserRole.STUDENT.value]
        if not_student:
            raise BusinessException(f"以下用户不是学员: {not_student}", ErrorCode.BAD_REQUEST)
        existing = set(self.members.existing_student_ids(course_id, ids))
        added = 0
        for sid in ids:
            if sid in existing:
                continue
            self.db.add(CourseMember(course_id=course_id, student_id=sid))
            added += 1
        self.db.commit()
        return {"added": added, "skipped": len(ids) - added}

    def remove_member(self, course_id: int, student_id: int) -> None:
        """移除参与学员。"""
        member = self.members.get_member(course_id, student_id)
        if member is None:
            raise NotFoundException("该学员不在课程中")
        self.members.delete(member)

    # ---------------- 批量导入 ----------------

    def import_data(self, req: ImportRequest) -> Dict[str, int]:
        """
        JSON 批量导入：用户按登录名去重，课程按编码 upsert，任务按序号 upsert，成员追加。
        全部在一个事务中完成，任一条出错整体回滚。

        Returns:
            各类数据的新增 / 更新计数
        """
        stats = {"users_created": 0, "users_skipped": 0, "courses_created": 0, "courses_updated": 0,
                 "tasks_created": 0, "tasks_updated": 0, "members_added": 0}
        try:
            for u in req.users:
                if self.users.get_by_username(u.username):
                    stats["users_skipped"] += 1
                    continue
                self.db.add(User(username=u.username, password_hash=hash_password(u.password),
                                 display_name=u.display_name, role=u.role.value, is_active=True))
                stats["users_created"] += 1
            self.db.flush()

            for c in req.courses:
                teacher = None
                if c.teacher_username:
                    teacher = self.users.get_by_username(c.teacher_username)
                    if teacher is None or teacher.role != UserRole.TEACHER.value:
                        raise BusinessException(f"课程 {c.code} 的讲师 {c.teacher_username} 不存在或不是讲师")
                basic = {"name": c.name, "dance_type": c.dance_type, "difficulty": c.difficulty,
                         "description": c.description, "teacher_id": teacher.id if teacher else None}
                course = self.courses.get_by_code(c.code)
                if course is None:
                    course = Course(code=c.code, **basic)
                    self.db.add(course)
                    self.db.flush()
                    stats["courses_created"] += 1
                else:
                    for k, v in basic.items():
                        setattr(course, k, v)
                    stats["courses_updated"] += 1

                by_seq = {t.seq: t for t in self.tasks.list_by_course(course.id)}
                for t in c.tasks:
                    values = t.model_dump()
                    if t.seq in by_seq:
                        for k, v in values.items():
                            setattr(by_seq[t.seq], k, v)
                        stats["tasks_updated"] += 1
                    else:
                        self.db.add(LearningTask(course_id=course.id, **values))
                        stats["tasks_created"] += 1

                students = self.users.list_by_usernames(c.student_usernames)
                unknown = set(c.student_usernames) - {s.username for s in students}
                if unknown:
                    raise BusinessException(f"课程 {c.code} 的学员不存在: {sorted(unknown)}")
                bad = [s.username for s in students if s.role != UserRole.STUDENT.value]
                if bad:
                    raise BusinessException(f"课程 {c.code} 中以下用户不是学员: {bad}")
                existing = set(self.members.existing_student_ids(course.id, [s.id for s in students]))
                for s in students:
                    if s.id not in existing:
                        self.db.add(CourseMember(course_id=course.id, student_id=s.id))
                        stats["members_added"] += 1
                self.db.flush()
            self.db.commit()
        except (BusinessException, IntegrityError):
            self.db.rollback()
            raise
        logger.info(f"批量导入完成: {stats}")
        return stats
