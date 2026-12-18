"""离线视频姿态提取：按时间戳抽帧 → RTMPose 出点 → 整段 One-Euro 平滑。"""
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from app.algorithms.pose3d.filters import one_euro
from app.algorithms.video_io import iter_frames


@dataclass
class PoseSamples:
    """抽帧结果：每个采样点的时间与关键点（未检测到人体为 None）。"""

    samples: List[Tuple[float, Optional[np.ndarray]]] = field(default_factory=list)
    aspect: float = 0.0

    @property
    def sampled(self) -> int:
        """采样帧总数。"""
        return len(self.samples)

    def valid(self) -> Tuple[List[float], List[np.ndarray]]:
        """有效帧的时间与关键点。"""
        times = [t for t, lm in self.samples if lm is not None]
        frames = [lm for _, lm in self.samples if lm is not None]
        return times, frames


def extract_poses(path: str, target_fps: float, max_seconds: Optional[float]) -> PoseSamples:
    """
    逐帧提取 33 点关键点（与实时链路同一套 RTMPose 出点口径）。

    Args:
        path: 本地视频路径
        target_fps: 抽帧帧率
        max_seconds: 最长分析秒数

    Returns:
        PoseSamples
    """
    from app.algorithms.realtime_pose import begin_video, detect_landmarks, end_video

    result = PoseSamples()
    try:
        begin_video()
        for t, frame in iter_frames(path, target_fps, max_seconds):
            if not result.aspect:
                h, w = frame.shape[:2]
                result.aspect = w / h if h else 0.0
            result.samples.append((round(float(t), 3), detect_landmarks(frame, stream=True)))
    finally:
        end_video()
    return result


def smooth_frames(frames: List[np.ndarray], fps: float) -> List[np.ndarray]:
    """整段平滑 x / y，压住逐帧独立出点的抖动。"""
    if len(frames) < 3:
        return frames
    seq = np.stack(frames, axis=0).astype(np.float64)
    seq[:, :, :2] = one_euro(seq[:, :, :2], fps=fps, min_cutoff=1.2, beta=0.02)
    return [seq[i] for i in range(len(seq))]
