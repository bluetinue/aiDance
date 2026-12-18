"""课程、成员与学习任务仓储。"""
from typing import List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models.course import Course, CourseMember, LearningTask
from app.db.repositories.base_repository import BaseRepository


class CourseRepository(BaseRepository[Course]):
    """课程仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(Course, db)

    def get_with_tasks(self, course_id: int) -> Optional[Course]:
        """查询课程并预加载学习任务。"""
        stmt = select(Course).where(Course.id == course_id).options(selectinload(Course.tasks))
        return self.db.scalars(stmt).unique().first()

    def get_by_code(self, code: str) -> Optional[Course]:
        """根据课程编码查询。"""
        return self.db.scalars(select(Course).where(Course.code == code)).unique().first()

    def list_all(self, keyword: Optional[str], offset: int, limit: int) -> List[Course]:
        """管理端课程列表。"""
        stmt = select(Course).options(selectinload(Course.tasks))
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(Course.name.like(like) | Course.code.like(like))
        stmt = stmt.order_by(Course.id).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).unique().all())

    def list_by_teacher(self, teacher_id: int) -> List[Course]:
        """讲师负责的课程。"""
        stmt = (
            select(Course)
            .where(Course.teacher_id == teacher_id)
            .options(selectinload(Course.tasks))
            .order_by(Course.id)
        )
        return list(self.db.scalars(stmt).unique().all())

    def list_by_student(self, student_id: int) -> List[Course]:
        """学员参与的课程。"""
        stmt = (
            select(Course)
            .join(CourseMember, CourseMember.course_id == Course.id)
            .where(CourseMember.student_id == student_id)
            .options(selectinload(Course.tasks))
            .order_by(Course.id)
        )
        return list(self.db.scalars(stmt).unique().all())


class CourseMemberRepository(BaseRepository[CourseMember]):
    """课程成员仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(CourseMember, db)

    def is_member(self, course_id: int, student_id: int) -> bool:
        """学员是否参与该课程。"""
        stmt = select(func.count()).select_from(CourseMember).where(
            CourseMember.course_id == course_id, CourseMember.student_id == student_id
        )
        return bool(self.db.scalar(stmt))

    def list_by_course(self, course_id: int) -> List[CourseMember]:
        """课程全部成员。"""
        stmt = select(CourseMember).where(CourseMember.course_id == course_id).order_by(CourseMember.id)
        return list(self.db.scalars(stmt).unique().all())

    def existing_student_ids(self, course_id: int, student_ids: Sequence[int]) -> List[int]:
        """返回已在课程中的学员 ID。"""
        if not student_ids:
            return []
        stmt = select(CourseMember.student_id).where(
            CourseMember.course_id == course_id, CourseMember.student_id.in_(list(student_ids))
        )
        return list(self.db.scalars(stmt).all())

    def get_member(self, course_id: int, student_id: int) -> Optional[CourseMember]:
        """查询单个成员关系。"""
        stmt = select(CourseMember).where(
            CourseMember.course_id == course_id, CourseMember.student_id == student_id
        )
        return self.db.scalars(stmt).unique().first()


class LearningTaskRepository(BaseRepository[LearningTask]):
    """学习任务仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(LearningTask, db)

    def list_by_course(self, course_id: int) -> List[LearningTask]:
        """课程下全部任务（按序号）。"""
        stmt = select(LearningTask).where(LearningTask.course_id == course_id).order_by(
            LearningTask.seq, LearningTask.id
        )
        return list(self.db.scalars(stmt).all())

    def next_seq(self, course_id: int) -> int:
        """课程下一个任务序号。"""
        stmt = select(func.max(LearningTask.seq)).where(LearningTask.course_id == course_id)
        return int(self.db.scalar(stmt) or 0) + 1
