"""数据库任务队列 + 专用后台线程池。

- 入队：业务事务内写入 BackgroundJob(pending)，提交后调用 wake() 唤醒线程；
- 消费：N 个守护线程轮询领取任务（带状态条件的原子更新），与实时比对请求线程隔离；
- 重试：处理器抛出可恢复异常时重新排队，超过 JOB_MAX_ATTEMPTS 后放弃并回调 on_give_up；
- 恢复：服务启动时把上次中断的 running 任务放回队列。
"""
import logging
import threading
from datetime import datetime
from typing import Dict, List, Optional, Protocol

import cv2
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config.config import settings
from app.core.enums import JobStatus, JobType
from app.db.models.job import BackgroundJob
from app.db.repositories.job_repository import BackgroundJobRepository
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)

# 处理器内可能出现、且值得重试的异常类型
RECOVERABLE_ERRORS = (
    ValueError,
    RuntimeError,
    OSError,
    KeyError,
    IndexError,
    TypeError,
    ArithmeticError,
    SQLAlchemyError,
    cv2.error,
)


class JobHandler(Protocol):
    """任务处理器协议。"""

    def run(self, ref_id: int) -> None:
        """执行任务；业务性失败应自行落库并正常返回，只有异常才触发重试。"""

    def on_give_up(self, ref_id: int, error: str) -> None:
        """超过最大重试次数后的兜底处理。"""


class JobQueue:
    """数据库任务队列。"""

    def __init__(self) -> None:
        self._handlers: Dict[str, JobHandler] = {}
        self._threads: List[threading.Thread] = []
        self._wake = threading.Event()
        self._stop = threading.Event()

    def register(self, job_type: JobType, handler: JobHandler) -> None:
        """注册任务处理器。"""
        self._handlers[job_type.value] = handler

    def enqueue(self, db: Session, job_type: JobType, ref_id: int) -> BackgroundJob:
        """
        在调用方事务内追加任务（不提交）；调用方提交后需调用 wake()。

        Args:
            db: 调用方会话
            job_type: 任务类型
            ref_id: 关联业务 ID

        Returns:
            新建的任务
        """
        job = BackgroundJob(job_type=job_type.value, ref_id=ref_id, status=JobStatus.PENDING.value, attempts=0)
        db.add(job)
        db.flush()
        return job

    def wake(self) -> None:
        """唤醒空闲线程立即领取任务。"""
        self._wake.set()

    def start(self) -> None:
        """恢复中断任务并启动后台线程。"""
        if self._threads:
            return
        self._stop.clear()
        self._recover()
        for i in range(settings.WORKER_CONCURRENCY):
            t = threading.Thread(target=self._loop, name=f"dance-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)
        logger.info(f"后台任务线程已启动: concurrency={settings.WORKER_CONCURRENCY}")

    def stop(self, timeout: float = 5.0) -> None:
        """通知线程退出并等待。"""
        self._stop.set()
        self._wake.set()
        for t in self._threads:
            t.join(timeout=timeout)
        self._threads.clear()

    def _recover(self) -> None:
        """把上次服务中断时仍在执行的任务放回队列，已达重试上限的直接放弃。"""
        db = SessionLocal()
        give_up: List[BackgroundJob] = []
        try:
            for job in BackgroundJobRepository(db).list_running():
                if job.attempts >= settings.JOB_MAX_ATTEMPTS:
                    job.status = JobStatus.FAILED.value
                    job.last_error = "服务重启时任务中断且已达重试上限"
                    job.finished_at = datetime.now()
                    give_up.append(job)
                else:
                    job.status = JobStatus.PENDING.value
                    logger.warning(f"恢复中断任务: job_id={job.id}, type={job.job_type}")
            db.commit()
        finally:
            db.close()
        for job in give_up:
            self._give_up(job.job_type, job.ref_id, job.last_error or "")

    def _give_up(self, job_type: str, ref_id: int, error: str) -> None:
        handler = self._handlers.get(job_type)
        if handler is None:
            return
        try:
            handler.on_give_up(ref_id, error)
        except RECOVERABLE_ERRORS as exc:
            logger.error(f"任务放弃回调失败: type={job_type}, ref_id={ref_id}, err={exc}", exc_info=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self._claim()
            if job is None:
                self._wake.wait(timeout=settings.WORKER_POLL_SECONDS)
                self._wake.clear()
                continue
            self._execute(job)

    def _claim(self) -> Optional[BackgroundJob]:
        db = SessionLocal()
        try:
            return BackgroundJobRepository(db).claim_next()
        except SQLAlchemyError as exc:
            logger.error(f"领取任务失败: {exc}", exc_info=True)
            return None
        finally:
            db.close()

    def _execute(self, job: BackgroundJob) -> None:
        handler = self._handlers.get(job.job_type)
        if handler is None:
            self._finish(job.id, JobStatus.FAILED, f"未注册的任务类型: {job.job_type}")
            return
        logger.info(f"开始执行任务: job_id={job.id}, type={job.job_type}, ref_id={job.ref_id}, attempt={job.attempts}")
        try:
            handler.run(job.ref_id)
        except RECOVERABLE_ERRORS as exc:
            logger.error(f"任务执行异常: job_id={job.id}, attempt={job.attempts}, err={exc}", exc_info=True)
            if job.attempts < settings.JOB_MAX_ATTEMPTS:
                self._finish(job.id, JobStatus.PENDING, repr(exc))
                self._wake.set()
            else:
                self._finish(job.id, JobStatus.FAILED, repr(exc))
                self._give_up(job.job_type, job.ref_id, repr(exc))
            return
        self._finish(job.id, JobStatus.SUCCEEDED, None)

    def _finish(self, job_id: int, status: JobStatus, error: Optional[str]) -> None:
        db = SessionLocal()
        try:
            job = db.get(BackgroundJob, job_id)
            if job is None:
                return
            job.status = status.value
            job.last_error = error
            if status in (JobStatus.SUCCEEDED, JobStatus.FAILED):
                job.finished_at = datetime.now()
            db.commit()
        except SQLAlchemyError as exc:
            logger.error(f"更新任务状态失败: job_id={job_id}, err={exc}", exc_info=True)
            db.rollback()
        finally:
            db.close()


job_queue = JobQueue()
