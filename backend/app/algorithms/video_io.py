"""视频读取：按时间戳抽帧，兼容浏览器 MediaRecorder 产出的 webm（帧率元数据常常不可信）。"""
from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

import cv2
import numpy as np

_FALLBACK_FPS = 30.0


@dataclass
class VideoProbe:
    """视频基础信息。"""

    readable: bool
    width: int = 0
    height: int = 0

    @property
    def aspect(self) -> float:
        """宽高比。"""
        return self.width / self.height if self.height else 0.0


def probe_video(path: str) -> VideoProbe:
    """
    检查视频能否打开并解码出首帧。

    Args:
        path: 本地视频路径

    Returns:
        VideoProbe；无法解码时 readable=False
    """
    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            return VideoProbe(readable=False)
        ok, frame = cap.read()
        if not ok or frame is None or frame.size == 0:
            return VideoProbe(readable=False)
        h, w = frame.shape[:2]
        return VideoProbe(readable=True, width=int(w), height=int(h))
    finally:
        cap.release()


def _sane_fps(fps: float) -> float:
    """过滤 0、NaN 与 webm 常见的 1000fps 等异常值。"""
    if not fps or np.isnan(fps) or fps < 1.0 or fps > 120.0:
        return _FALLBACK_FPS
    return float(fps)


def iter_frames(
    path: str, target_fps: float, max_seconds: Optional[float] = None
) -> Iterator[Tuple[float, np.ndarray]]:
    """
    按目标帧率抽帧。优先使用解码器给出的时间戳，时间戳不可用时退回 帧号 / 帧率。

    Args:
        path: 本地视频路径
        target_fps: 目标帧率
        max_seconds: 最长读取秒数，None 表示读完整段

    Yields:
        (秒数, BGR 图像)
    """
    cap = cv2.VideoCapture(path)
    fps = _sane_fps(cap.get(cv2.CAP_PROP_FPS))
    interval = 1.0 / max(target_fps, 0.1)
    next_t = 0.0
    last_t = -1.0
    idx = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            pos_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
            t = pos_ms / 1000.0 if pos_ms and pos_ms > 0 else idx / fps
            if t <= last_t:
                t = last_t + 1.0 / fps
            last_t = t
            idx += 1
            if max_seconds is not None and t > max_seconds:
                break
            if t + 1e-6 >= next_t:
                next_t = t + interval
                yield t, frame
    finally:
        cap.release()


def scan_duration(path: str) -> float:
    """
    通过完整解码得到视频真实时长（webm 的时长元数据经常缺失）。

    Args:
        path: 本地视频路径

    Returns:
        时长（秒），无法解码返回 0
    """
    cap = cv2.VideoCapture(path)
    fps = _sane_fps(cap.get(cv2.CAP_PROP_FPS))
    last_t = 0.0
    idx = 0
    try:
        while cap.grab():
            pos_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
            t = pos_ms / 1000.0 if pos_ms and pos_ms > 0 else idx / fps
            last_t = max(last_t, t)
            idx += 1
    finally:
        cap.release()
    if idx == 0:
        return 0.0
    return last_t + 1.0 / fps
