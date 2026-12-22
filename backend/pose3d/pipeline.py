"""视频 → 3D 关节角序列的完整处理链路。

流程：解码抽帧 → RTMPose-x 2D → 插值/平滑 → MotionBERT 3D → 平滑/归一化 → 关节角。
"""
import time

import cv2
import numpy as np

from .filters import fill_low_confidence, one_euro
from .joints import compute_angles, normalize_scale
from .lifting import coco_to_h36m, normalize_body_scale, normalize_screen
from .models import MotionBertLifter, Pose2DEngine

_POSE_ENGINE = None
_LIFTER = None


def _engines():
    """惰性创建并复用全局模型实例。"""
    global _POSE_ENGINE, _LIFTER
    if _POSE_ENGINE is None:
        _POSE_ENGINE = Pose2DEngine()
    if _LIFTER is None:
        _LIFTER = MotionBertLifter()
    return _POSE_ENGINE, _LIFTER


def read_video(path, target_fps=30.0, max_seconds=90.0):
    """按目标帧率解码视频。

    Args:
        path: 视频文件路径。
        target_fps: 目标采样帧率，原视频更高时会降采样。
        max_seconds: 最大分析时长，超出部分截断（自测阶段控制耗时）。

    Returns:
        (frames, fps, (width, height), 原始时长秒)。
        解码失败时 frames 为空列表。
    """
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return [], 0.0, (0, 0), 0.0

    src_fps = cap.get(cv2.CAP_PROP_FPS) or target_fps
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = total / src_fps if src_fps > 0 else 0.0

    step = max(1, int(round(src_fps / target_fps)))
    fps = src_fps / step
    limit = int(max_seconds * fps)

    frames = []
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % step == 0:
            frames.append(frame)
            if len(frames) >= limit:
                break
        idx += 1
    cap.release()
    return frames, fps, (width, height), duration


def analyze_video(path, target_fps=30.0, max_seconds=90.0):
    """把视频转成逐帧 3D 关节角与 3D 坐标序列。

    Args:
        path: 视频路径。
        target_fps: 采样帧率。
        max_seconds: 最大分析时长。

    Returns:
        dict：
            angles (T,10) 弧度、pose3d (T,17,3)、times (T,) 秒、
            fps、duration、frame_count、timing（各阶段耗时秒）。

    Raises:
        ValueError: 视频无法解码或有效帧不足。
    """
    t0 = time.time()
    frames, fps, (width, height), duration = read_video(
        path, target_fps=target_fps, max_seconds=max_seconds
    )
    if len(frames) < 10:
        raise ValueError("视频解码失败或有效帧不足 10 帧")

    pose_engine, lifter = _engines()

    t1 = time.time()
    kp, conf = pose_engine.extract(frames)
    t2 = time.time()

    # 2D：低置信度插值 + One-Euro 平滑，抑制单帧抖动
    kp, valid, conf = fill_low_confidence(kp, conf, thresh=0.3)
    valid_ratio = float(np.mean(valid)) if len(valid) else 0.0
    if valid_ratio < 0.35:
        raise ValueError("有效人体帧比例过低，请保证全身入镜、光线充足后重试")
    kp = one_euro(kp, fps=fps, min_cutoff=1.2, beta=0.01)

    t3 = time.time()
    h36m = coco_to_h36m(kp, conf)
    # 2D 关键点（H36M-17）归一化到 [0,1]，供报告页把骨架叠回学员视频画面
    kp2d = h36m[:, :, :2].astype(np.float64).copy()
    kp2d[..., 0] /= max(width, 1)
    kp2d[..., 1] /= max(height, 1)
    norm2d = normalize_screen(h36m, width, height)
    norm2d = normalize_body_scale(norm2d)
    pose3d = lifter.infer(norm2d)
    t4 = time.time()

    # 3D：再次平滑，然后按骨骼尺度归一化
    pose3d = one_euro(pose3d, fps=fps, min_cutoff=1.0, beta=0.008)
    pose3d = normalize_scale(pose3d)

    angles = compute_angles(pose3d)
    times = np.arange(len(angles), dtype=np.float64) / max(fps, 1e-6)

    return {
        "angles": angles,
        "pose3d": pose3d,
        "kp2d": kp2d,
        "times": times,
        "fps": float(fps),
        "aspect": float(width / height) if height else 4 / 3,
        "duration": float(len(frames) / max(fps, 1e-6)),
        "source_duration": float(duration),
        "frame_count": int(len(frames)),
        "valid_ratio": valid_ratio,
        "timing": {
            "pose2d": round(t2 - t1, 2),
            "lifting": round(t4 - t3, 2),
            "total": round(time.time() - t0, 2),
        },
    }
