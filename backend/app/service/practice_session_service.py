"""实时练习会话（13-04 录制伴学 / 13-05 预览指标）：会话状态保存在进程内存中。"""
import logging
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.algorithms.companion_realtime import RealtimeEvaluator
from app.config.config import settings
from app.core.error_code import ErrorCode
from app.core.exceptions import BusinessException, ForbiddenException
from app.db.models.demo_video import DemoVideo
from app.db.models.user import User
from app.service.progress_service import AccessService
from app.service.template_cache import get_bundle

logger = logging.getLogger(__name__)


@dataclass
class PracticeSession:
    """单次录制会话。"""

    session_id: str
    student_id: int
    task_id: int
    demo_video_id: int
    duration_limit: float
    aspect: Optional[float]
    evaluator: RealtimeEvaluator
    smoother: Any
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)


class PracticeSessionManager:
    """内存会话表：LRU 淘汰 + 过期清理。"""

    def __init__(self) -> None:
        self._sessions: "OrderedDict[str, PracticeSession]" = OrderedDict()
        self._lock = threading.Lock()

    def _evict(self) -> None:
        now = time.time()
        expired = [k for k, s in self._sessions.items() if now - s.last_active > settings.PRACTICE_SESSION_TTL_SECONDS]
        for k in expired:
            self._sessions.pop(k, None)
        while len(self._sessions) > settings.PRACTICE_SESSION_MAX:
            self._sessions.popitem(last=False)

    def create(self, db: Session, student: User, task_id: int, aspect: Optional[float]) -> Dict[str, Any]:
        """
        创建会话（13-03 倒计时结束时调用）。

        Raises:
            BusinessException: 示范未发布或骨架缺失
        """
        from app.algorithms.realtime_pose import LandmarkSmoother

        task = AccessService(db).get_task(task_id, student)
        demo = db.get(DemoVideo, task.published_demo_id) if task.published_demo_id else None
        if demo is None:
            raise BusinessException("该任务示范尚未发布，暂不能练习", ErrorCode.DEMO_NOT_PUBLISHED)
        bundle = get_bundle(demo.id, demo.template_key)
        if bundle is None:
            raise BusinessException("示范骨架数据缺失", ErrorCode.NOT_FOUND)
        session = PracticeSession(
            session_id=uuid.uuid4().hex,
            student_id=student.id,
            task_id=task.id,
            demo_video_id=demo.id,
            duration_limit=float(task.demo_duration_sec),
            aspect=aspect,
            evaluator=RealtimeEvaluator(bundle=bundle, min_interval=settings.CORRECTION_MIN_INTERVAL_SECONDS),
            smoother=LandmarkSmoother(min_cutoff=1.0, beta=0.015),
        )
        with self._lock:
            self._evict()
            self._sessions[session.session_id] = session
        logger.info(f"创建实时练习会话: session={session.session_id}, task_id={task.id}, student_id={student.id}")
        return {
            "session_id": session.session_id,
            "task_id": task.id,
            "duration_limit_sec": session.duration_limit,
            "demo_video_id": demo.id,
            "template_frame_count": len(bundle.frames),
        }

    def get(self, session_id: str, student: User) -> PracticeSession:
        """
        获取会话并校验归属。

        Raises:
            BusinessException: 会话不存在或已过期
            ForbiddenException: 会话不属于当前学员
        """
        with self._lock:
            session = self._sessions.get(session_id)
            if session is not None:
                self._sessions.move_to_end(session_id)
        if session is None:
            raise BusinessException("练习会话不存在或已过期，请重新开始录制", ErrorCode.SESSION_EXPIRED)
        if session.student_id != student.id:
            raise ForbiddenException("无权访问该练习会话")
        session.last_active = time.time()
        return session

    async def process_frame(self, session_id: str, student: User, data: bytes, t: float) -> Dict[str, Any]:
        """
        处理一帧画面：出画时暂停识别；超过示范时长上限返回 time_limit 由客户端自动停止。

        Returns:
            ok=True 时含 landmarks / metrics / levels / correction；ok=False 时含 reason
        """
        from app.algorithms.realtime_pose import decode_image, detect_landmarks

        session = self.get(session_id, student)
        if t > session.duration_limit:
            return {"ok": False, "reason": "time_limit", "message": "已到达录制时长上限，自动停止录制"}
        img, aspect = decode_image(data)
        if img is None:
            raise BusinessException("图片解码失败", ErrorCode.BAD_REQUEST)
        lm = await run_in_threadpool(detect_landmarks, img, True)
        if lm is None:
            session.evaluator.out_of_frame_count += 1
            return {"ok": False, "reason": "out_of_frame", "message": "人体出画，已暂停动作识别，回到画面后自动继续"}
        with session.lock:
            lm = session.smoother.update(lm)
            result = session.evaluator.update(lm, float(t), aspect or session.aspect)
        result["ok"] = True
        result["landmarks"] = [[round(float(v), 4) for v in row[:2]] + [round(float(row[3]), 3)] for row in lm]
        return result

    def summary(self, session_id: str, student: User) -> Dict[str, Any]:
        """13-05 指标摘要：四项平均值 / 峰值 / 最低值与初步总体评分。"""
        session = self.get(session_id, student)
        with session.lock:
            data = session.evaluator.summary()
        data.update({"session_id": session.session_id, "task_id": session.task_id})
        return data

    def peek_summary(self, session_id: Optional[str], student_id: int, task_id: int) -> Optional[Dict[str, Any]]:
        """提交练习时附带的预览快照（会话不存在或不匹配时返回 None）。"""
        if not session_id:
            return None
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None or session.student_id != student_id or session.task_id != task_id:
            return None
        with session.lock:
            return session.evaluator.summary()


session_manager = PracticeSessionManager()
