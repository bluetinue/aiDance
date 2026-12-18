"""查看示范（13-02 / 13-09 一致）与录前检测（13-03 / 13-10 共用）。"""
from typing import Any, Dict

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.algorithms import capture_check as cc
from app.config.config import settings
from app.core.error_code import ErrorCode
from app.core.exceptions import BusinessException
from app.db.models.course import LearningTask
from app.db.models.demo_video import DemoVideo
from app.db.models.user import User
from app.service.progress_service import AccessService
from app.service.template_cache import get_bundle
from app.storage.file_storage import get_storage


class DemoViewService:
    """示范播放信息与标准骨架。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.access = AccessService(db)

    def _published(self, user: User, task_id: int) -> tuple[LearningTask, DemoVideo]:
        task = self.access.get_task(task_id, user)
        demo = self.db.get(DemoVideo, task.published_demo_id) if task.published_demo_id else None
        if demo is None:
            raise BusinessException("该任务示范尚未发布", ErrorCode.DEMO_NOT_PUBLISHED)
        return task, demo

    def get_demo(self, user: User, task_id: int) -> Dict[str, Any]:
        """浮层播放器所需信息：任务名称、类型、示范时长与视频地址。"""
        task, demo = self._published(user, task_id)
        return {
            "task_id": task.id,
            "task_name": task.name,
            "task_type": task.task_type,
            "demo_duration_sec": task.demo_duration_sec,
            "video_duration_sec": demo.duration_sec,
            "video_url": get_storage().url(demo.video_key),
            "demo_video_id": demo.id,
        }

    def get_skeleton(self, user: User, task_id: int) -> Dict[str, Any]:
        """标准舞者骨架（x / y 三位小数），供录制时叠加示范跟练图层。"""
        _, demo = self._published(user, task_id)
        bundle = get_bundle(demo.id, demo.template_key)
        if bundle is None:
            raise BusinessException("示范骨架数据缺失", ErrorCode.NOT_FOUND)
        return {"fps": bundle.fps, "aspect": bundle.aspect, "frame_count": len(bundle.lite_frames),
                "frames": bundle.lite_frames}


async def check_capture_frame(data: bytes) -> Dict[str, Any]:
    """
    录前检测：单帧判定光线、动作出镜、全身入镜，三项全部通过才允许开始录制。

    Args:
        data: JPEG / PNG 图片字节

    Returns:
        各项结论、引导文案与头部 / 双手 / 脚步检测点

    Raises:
        BusinessException: 图片无法解码
    """
    from app.algorithms.realtime_pose import decode_image, detect_landmarks

    img, _ = decode_image(data)
    if img is None:
        raise BusinessException("图片解码失败", ErrorCode.BAD_REQUEST)
    brightness = cc.frame_brightness(img)
    lm = await run_in_threadpool(detect_landmarks, img, False)
    conf = settings.KEYPOINT_CONF_MIN
    light_ok = brightness >= settings.BRIGHTNESS_MIN
    presence_ok = cc.body_in_frame(lm, conf)
    full_ok = cc.full_body_in_frame(lm, conf)
    missing = cc.missing_parts(lm, conf)
    return {
        "light": {"passed": light_ok, "brightness": round(brightness, 1),
                  "hint": None if light_ok else "光线偏暗，请到明亮处或打开灯光"},
        "presence": {"passed": presence_ok, "hint": None if presence_ok else "未检测到完整躯干，请站到画面中央"},
        "full_body": {"passed": full_ok, "missing": missing,
                      "hint": None if full_ok else f"请后退一些，确保{'、'.join(missing)}入镜"},
        "all_passed": light_ok and presence_ok and full_ok,
        "keypoints": cc.guide_points(lm, conf),
    }
