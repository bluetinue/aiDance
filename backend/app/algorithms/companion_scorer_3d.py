"""伴学正式评分（3D 可选引擎）：RTMPose-x + MotionBERT 结果映射到伴学四项指标与报告格式。"""
from typing import Any, Dict, List

import numpy as np

from app.algorithms import companion_metrics as cm
from app.algorithms.companion_scorer import (
    MAX_PROBLEMS,
    InsufficientSkeletonError,
    build_suggestions,
)
from app.core.enums import ProblemType

# H36M-17 索引
_PELVIS, _R_ANKLE, _L_ANKLE, _THORAX = 0, 3, 6, 8
_LIMB_ENDS = [3, 6, 13, 16]


def _amplitude(pose: np.ndarray) -> float:
    """四肢末端空间活动幅度（标准差之和）。"""
    return float(np.std(pose[:, _LIMB_ENDS, :], axis=0).sum())


def _balance_series(kp2d: np.ndarray, aspect: float) -> np.ndarray:
    """2D 骨架上髋部中心相对双脚中点的水平偏移（躯干长为单位）。"""
    k = aspect if aspect > 0 else 1.0
    pelvis = kp2d[:, _PELVIS].copy()
    ankles = (kp2d[:, _R_ANKLE] + kp2d[:, _L_ANKLE]) / 2.0
    torso = np.linalg.norm((kp2d[:, _THORAX] - kp2d[:, _PELVIS]) * [k, 1.0], axis=1) + 1e-6
    return (pelvis[:, 0] - ankles[:, 0]) * k / torso


def evaluate_practice_3d(student_video: str, teacher_video: str, teacher_duration: float) -> Dict[str, Any]:
    """
    3D 引擎评估学员练习。

    Args:
        student_video: 学员视频本地路径
        teacher_video: 示范视频本地路径
        teacher_duration: 任务示范时长（秒）

    Returns:
        与 companion_scorer.evaluate_practice 相同结构的结果

    Raises:
        InsufficientSkeletonError: 视频有效帧不足
        FileNotFoundError: MotionBERT 权重缺失
    """
    from app.algorithms import scorer3d
    from app.algorithms.pose3d import analyze_video

    try:
        student = analyze_video(student_video, max_seconds=teacher_duration * 1.2 + 1)
        teacher = analyze_video(teacher_video, max_seconds=teacher_duration + 1)
    except ValueError as exc:
        raise InsufficientSkeletonError(str(exc)) from exc
    base = scorer3d.evaluate_3d(student, teacher)

    ua, ta = _amplitude(np.asarray(student["pose3d"])), _amplitude(np.asarray(teacher["pose3d"]))
    extension = cm.extension_score(ua / max(ta, 1e-6))
    ub = _balance_series(np.asarray(student["kp2d"]), student["aspect"])
    tb = _balance_series(np.asarray(teacher["kp2d"]), teacher["aspect"])
    n = min(len(ub), len(tb))
    stability = cm.stability_from_offset_diff(float(np.mean(np.abs(ub[:n] - tb[:n])))) if n else 0.0

    scores = {
        "accuracy": float(base["dims"]["technique"]),
        "rhythm": float(base["dims"]["rhythm"]),
        "extension": extension,
        "stability": stability,
    }
    problems: List[Dict[str, Any]] = []
    for c in base.get("corrections", []):
        problems.append(cm.make_problem(
            c["start"], c["end"], c["joint"], ProblemType.ANGLE_DEVIATION,
            cm.severity_by_thresholds(float(c["peak_deg"]), 35.0, 20.0),
            f"{c['joint']}角度与示范相差约 {c['peak_deg']:.0f}°（{c['direction']}）",
            c["advice"],
            magnitude=float(c["peak_deg"]) / 35.0,
        ))
    problems = cm.select_problems(problems, MAX_PROBLEMS)
    completion = float(np.clip(student["duration"] / max(teacher_duration, 1e-3), 0.0, 1.0)) * float(
        student.get("valid_ratio", 1.0)
    )
    return {
        "scores": {k: round(v, 1) for k, v in scores.items()},
        "total": round(cm.weighted_total(scores), 1),
        "dimensions": cm.build_dimensions(scores),
        "completion": round(completion, 3),
        "sample_frames": int(student["frame_count"]),
        "problems": problems,
        "suggestions": build_suggestions(problems, scores),
    }
