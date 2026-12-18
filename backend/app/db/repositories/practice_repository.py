"""练习提交与评估报告仓储。"""
from typing import Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import SubmissionStatus
from app.db.models.practice import EvaluationReport, PracticeSubmission
from app.db.repositories.base_repository import BaseRepository


class PracticeSubmissionRepository(BaseRepository[PracticeSubmission]):
    """练习提交仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(PracticeSubmission, db)

    def get_processing(self, task_id: int, student_id: int) -> Optional[PracticeSubmission]:
        """学员在该任务下处理中的提交。"""
        stmt = select(PracticeSubmission).where(
            PracticeSubmission.task_id == task_id,
            PracticeSubmission.student_id == student_id,
            PracticeSubmission.status == SubmissionStatus.PROCESSING.value,
        )
        return self.db.scalars(stmt).first()

    def list_by_student_tasks(
        self, student_id: int, task_ids: Sequence[int]
    ) -> List[PracticeSubmission]:
        """学员在一组任务下的全部提交（按时间倒序）。"""
        if not task_ids:
            return []
        stmt = (
            select(PracticeSubmission)
            .where(
                PracticeSubmission.student_id == student_id,
                PracticeSubmission.task_id.in_(list(task_ids)),
            )
            .order_by(PracticeSubmission.id.desc())
        )
        return list(self.db.scalars(stmt).all())


class EvaluationReportRepository(BaseRepository[EvaluationReport]):
    """评估报告仓储。"""

    def __init__(self, db: Session) -> None:
        super().__init__(EvaluationReport, db)

    def get_by_submission(self, submission_id: int) -> Optional[EvaluationReport]:
        """根据提交查询报告。"""
        stmt = select(EvaluationReport).where(EvaluationReport.submission_id == submission_id)
        return self.db.scalars(stmt).first()

    def get_by_student_task(self, student_id: int, task_id: int) -> Optional[EvaluationReport]:
        """学员在某任务下的报告（每个任务仅一份有效报告）。"""
        stmt = (
            select(EvaluationReport)
            .where(EvaluationReport.student_id == student_id, EvaluationReport.task_id == task_id)
            .order_by(EvaluationReport.id.desc())
            .limit(1)
        )
        return self.db.scalars(stmt).first()

    def map_by_student_tasks(self, student_id: int, task_ids: Sequence[int]) -> Dict[int, EvaluationReport]:
        """学员在一组任务下的报告，按任务 ID 索引。"""
        if not task_ids:
            return {}
        stmt = (
            select(EvaluationReport)
            .where(
                EvaluationReport.student_id == student_id,
                EvaluationReport.task_id.in_(list(task_ids)),
            )
            .order_by(EvaluationReport.id)
        )
        return {r.task_id: r for r in self.db.scalars(stmt).all()}
