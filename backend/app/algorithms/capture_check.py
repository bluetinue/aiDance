"""录前检测与视频检测的基础判定：光线、动作出镜、全身入镜。"""
from typing import Dict, List, Optional

import cv2
import numpy as np

from app.algorithms.pose_utils import (
    LEFT_ANKLE,
    LEFT_HIP,
    LEFT_SHOULDER,
    LEFT_WRIST,
    NOSE,
    RIGHT_ANKLE,
    RIGHT_HIP,
    RIGHT_SHOULDER,
    RIGHT_WRIST,
)

TORSO_POINTS = (LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP)
FULL_BODY_POINTS = (NOSE, LEFT_WRIST, RIGHT_WRIST, LEFT_ANKLE, RIGHT_ANKLE)
# 取景内展示的检测点：头部、双手、脚步
GUIDE_POINTS = {
    "head": NOSE,
    "left_hand": LEFT_WRIST,
    "right_hand": RIGHT_WRIST,
    "left_foot": LEFT_ANKLE,
    "right_foot": RIGHT_ANKLE,
}
_EDGE_MARGIN = 0.01


def frame_brightness(frame: np.ndarray) -> float:
    """
    画面平均亮度。

    Args:
        frame: BGR 图像

    Returns:
        0~255 的平均灰度
    """
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (160, max(1, int(160 * h / max(w, 1)))))
    return float(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).mean())


def _visible(lm: np.ndarray, idx: int, conf_min: float) -> bool:
    """关键点是否可信且位于画面内。"""
    x, y, _, conf = lm[idx]
    return (
        conf >= conf_min
        and _EDGE_MARGIN <= x <= 1 - _EDGE_MARGIN
        and _EDGE_MARGIN <= y <= 1 - _EDGE_MARGIN
    )


def body_in_frame(lm: Optional[np.ndarray], conf_min: float) -> bool:
    """动作出镜：检测到人体且躯干（双肩、双髋）可见。"""
    if lm is None:
        return False
    return all(_visible(lm, i, conf_min) for i in TORSO_POINTS)


def full_body_in_frame(lm: Optional[np.ndarray], conf_min: float) -> bool:
    """全身入镜：头部、双手、双脚均可见且在画面内。"""
    if lm is None:
        return False
    return body_in_frame(lm, conf_min) and all(_visible(lm, i, conf_min) for i in FULL_BODY_POINTS)


def missing_parts(lm: Optional[np.ndarray], conf_min: float) -> List[str]:
    """未入镜的部位名称，用于引导文案。"""
    if lm is None:
        return ["全身"]
    names = {"head": "头部", "left_hand": "左手", "right_hand": "右手", "left_foot": "左脚", "right_foot": "右脚"}
    return [names[k] for k, idx in GUIDE_POINTS.items() if not _visible(lm, idx, conf_min)]


def guide_points(lm: Optional[np.ndarray], conf_min: float) -> Dict[str, Optional[List[float]]]:
    """
    取景内检测点坐标（归一化），不可见的点返回 None。

    Args:
        lm: (33, 4) 关键点
        conf_min: 置信度下限

    Returns:
        {"head": [x, y] | None, ...}
    """
    out: Dict[str, Optional[List[float]]] = {}
    for key, idx in GUIDE_POINTS.items():
        if lm is not None and _visible(lm, idx, conf_min):
            out[key] = [round(float(lm[idx, 0]), 4), round(float(lm[idx, 1]), 4)]
        else:
            out[key] = None
    return out
