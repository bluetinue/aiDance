"""伴学实时比对：逐帧四项指标、单条纠错消息与录制期间指标汇总（13-04 / 13-05）。"""
import bisect
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np

from app.algorithms import companion_metrics as cm
from app.algorithms.pose_utils import (
    JOINTS,
    landmarks_to_array,
    mirror_landmarks,
    normalize_pose,
)
from app.algorithms.scorer import realtime_match, template_features
from app.core.enums import ProblemType

LIMB_OK_DEG, LIMB_WARN_DEG = 15.0, 35.0
SEARCH_FRAMES = 8
ANGLE_HINT_DEG = 25.0
AMPLITUDE_HINT_RATIO = 0.7
RHYTHM_HINT_SEC = 0.5
BALANCE_HINT_DIFF = 0.3
# 节奏偏移、重心偏移差逐帧噪声较大，按指数滑动平均后再计分
EMA_ALPHA = 0.35
# 前若干帧同时比对原方向与镜像方向，累计相似度高者锁定为本次会话方向
ORIENTATION_LOCK_FRAMES = 6
_SIDE_SWAP = str.maketrans({"左": "右", "右": "左"})


@dataclass
class TemplateBundle:
    """示范标准骨架及预计算特征。"""

    frames: List[np.ndarray]
    times: List[float]
    feats: Dict[str, np.ndarray]
    aspect: Optional[float]
    fps: float
    lite_frames: List[Dict[str, Any]]


@dataclass
class RealtimeEvaluator:
    """单个录制会话的实时评估状态。"""

    bundle: TemplateBundle
    min_interval: float
    samples: Dict[str, List[float]] = field(default_factory=lambda: {d.key: [] for d in cm.DIMENSIONS})
    frame_count: int = 0
    out_of_frame_count: int = 0
    _last_key: Optional[str] = None
    _last_t: float = -1e9
    _ema: Dict[str, float] = field(default_factory=dict)
    _orient_votes: List[float] = field(default_factory=lambda: [0.0, 0.0])
    mirrored: Optional[bool] = None

    def _window_sec(self) -> float:
        return SEARCH_FRAMES / max(self.bundle.fps, 1e-3)

    def _smoothed(self, key: str, value: float) -> float:
        prev = self._ema.get(key)
        cur = value if prev is None else EMA_ALPHA * value + (1.0 - EMA_ALPHA) * prev
        self._ema[key] = cur
        return cur

    def update(self, lm: np.ndarray, t: float, aspect: Optional[float]) -> Dict[str, Any]:
        """
        处理一帧学员关键点。

        Args:
            lm: (33, 4) 学员关键点（已平滑）
            t: 自录制开始的秒数
            aspect: 学员画面宽高比

        Returns:
            {"metrics", "levels", "limb_deg", "matched", "correction"}，correction 仅在有新消息时非空
        """
        b = self.bundle
        center = min(bisect.bisect_left(b.times, t), len(b.times) - 1)
        if self.mirrored is None:
            direct = realtime_match(lm, b.feats, center, search=SEARCH_FRAMES, aspect=aspect)
            flipped = realtime_match(mirror_landmarks(lm), b.feats, center, search=SEARCH_FRAMES, aspect=aspect)
            self._orient_votes[0] += direct[0]
            self._orient_votes[1] += flipped[0]
            use_flip = self._orient_votes[1] > self._orient_votes[0]
            if self.frame_count + 1 >= ORIENTATION_LOCK_FRAMES:
                self.mirrored = use_flip
            if use_flip:
                lm = mirror_landmarks(lm)
            sim, angle_err, matched, limb_cos = flipped if use_flip else direct
        else:
            if self.mirrored:
                lm = mirror_landmarks(lm)
            sim, angle_err, matched, limb_cos = realtime_match(lm, b.feats, center, search=SEARCH_FRAMES, aspect=aspect)

        user_norm = normalize_pose(lm, aspect)
        tpl_norm = b.feats["norms"][matched]
        overall, arm, leg = cm.extension_ratio(user_norm, tpl_norm)
        offset_sec = self._smoothed("offset", float(b.times[matched] - b.times[center]))
        bal_diff = self._smoothed("balance", cm.balance_offset(user_norm) - cm.balance_offset(tpl_norm))

        metrics = {
            "accuracy": cm.accuracy_from_similarity(sim, angle_err),
            "rhythm": cm.rhythm_from_offset(offset_sec, self._window_sec()),
            "extension": cm.extension_score(overall),
            "stability": cm.stability_from_offset_diff(bal_diff),
        }
        for k, v in metrics.items():
            self.samples[k].append(v)
        self.frame_count += 1

        limb_deg = np.degrees(np.arccos(np.clip(limb_cos, -1.0, 1.0)))
        if self.mirrored:
            # 肢体顺序为 左上臂/左前臂/右上臂/右前臂/左大腿/左小腿/右大腿/右小腿，换回学员原始左右
            limb_deg = limb_deg[[2, 3, 0, 1, 6, 7, 4, 5]]
        levels = [0 if d < LIMB_OK_DEG else (1 if d < LIMB_WARN_DEG else 2) for d in limb_deg]
        correction = None
        if self.mirrored is not None:
            correction = self._pick_correction(t, angle_err, lm, user_norm, tpl_norm, arm, leg, offset_sec, bal_diff)
        if correction and self.mirrored:
            correction["part"] = correction["part"].translate(_SIDE_SWAP)
            correction["suggestion"] = correction["suggestion"].translate(_SIDE_SWAP)
        return {
            "metrics": {k: round(v, 1) for k, v in metrics.items()},
            "levels": levels,
            "limb_deg": [round(float(d), 1) for d in limb_deg],
            "matched": int(matched),
            "correction": correction,
        }

    def _pick_correction(
        self,
        t: float,
        angle_err: np.ndarray,
        lm: np.ndarray,
        user_norm: np.ndarray,
        tpl_norm: np.ndarray,
        arm: float,
        leg: float,
        offset_sec: float,
        bal_diff: float,
    ) -> Optional[Dict[str, Any]]:
        """按严重度挑选一条纠错消息；同一问题在最短间隔内不重复推送。"""
        candidates = []
        worst = int(np.argmax(angle_err))
        deg = float(np.degrees(angle_err[worst]))
        if deg > ANGLE_HINT_DEG:
            name = JOINTS[worst][3]
            a, b_, c, _ = JOINTS[worst]
            u_ang = _angle(user_norm, a, b_, c)
            t_ang = _angle(tpl_norm, a, b_, c)
            big, small = cm.JOINT_ADVICE.get(name, ("与示范差异较大", "与示范差异较大"))
            candidates.append((deg / 45.0, name, ProblemType.ANGLE_DEVIATION,
                               cm.severity_by_thresholds(deg, 45.0, 30.0), big if u_ang > t_ang else small))
        low_part, low_ratio = ("手臂", arm) if arm <= leg else ("腿部", leg)
        if low_ratio < AMPLITUDE_HINT_RATIO:
            candidates.append(((1 - low_ratio) / 0.5, low_part, ProblemType.INSUFFICIENT_AMPLITUDE,
                               cm.severity_by_thresholds(1 - low_ratio, 0.5, 0.35),
                               cm.PROBLEM_ADVICE[ProblemType.INSUFFICIENT_AMPLITUDE]))
        if abs(offset_sec) > RHYTHM_HINT_SEC:
            ptype = ProblemType.RHYTHM_FAST if offset_sec > 0 else ProblemType.RHYTHM_SLOW
            candidates.append((abs(offset_sec) / 0.8, "整体", ptype,
                               cm.severity_by_thresholds(abs(offset_sec), 0.75, 0.6), cm.PROBLEM_ADVICE[ptype]))
        if abs(bal_diff) > BALANCE_HINT_DIFF:
            candidates.append((abs(bal_diff) / 0.6, "重心", ProblemType.UNSTABLE_BALANCE,
                               cm.severity_by_thresholds(abs(bal_diff), 0.6, 0.45),
                               cm.PROBLEM_ADVICE[ProblemType.UNSTABLE_BALANCE]))
        if not candidates:
            return None
        _, part, ptype, severity, advice = max(candidates, key=lambda c: c[0])
        key = f"{part}:{ptype.value}"
        if key == self._last_key and t - self._last_t < self.min_interval * 2:
            return None
        if t - self._last_t < self.min_interval:
            return None
        self._last_key, self._last_t = key, t
        return {
            "time": cm.format_mmss(t),
            "t": round(float(t), 2),
            "part": part,
            "problem_type": ptype.value,
            "problem_type_label": ptype.label,
            "severity": severity.value,
            "severity_label": severity.label,
            "suggestion": advice,
        }

    def summary(self) -> Dict[str, Any]:
        """
        录制期间指标汇总（13-05）：各项平均值 / 峰值 / 最低值 + 初步总体评分（取整）。

        Returns:
            汇总字典；尚无有效帧时各项为 None
        """
        metrics = []
        averages: Dict[str, float] = {}
        for d in cm.DIMENSIONS:
            vals = self.samples[d.key]
            if vals:
                avg = float(np.mean(vals))
                averages[d.key] = avg
                metrics.append({"key": d.key, "name": d.name, "weight": d.weight, "avg": round(avg, 1),
                                "peak": round(float(np.max(vals)), 1), "min": round(float(np.min(vals)), 1)})
            else:
                metrics.append({"key": d.key, "name": d.name, "weight": d.weight, "avg": None, "peak": None, "min": None})
        preliminary = int(round(cm.weighted_total(averages))) if averages else None
        return {
            "metrics": metrics,
            "preliminary_score": preliminary,
            "valid_frames": self.frame_count,
            "out_of_frame_frames": self.out_of_frame_count,
            "mirrored": self.mirrored,
        }


def _angle(norm: np.ndarray, a: int, b: int, c: int) -> float:
    """∠ABC（弧度）。"""
    ba, bc = norm[a] - norm[b], norm[c] - norm[b]
    cos = float(np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc) + 1e-9))
    return float(np.arccos(np.clip(cos, -1.0, 1.0)))


def build_bundle(template: Dict[str, Any]) -> TemplateBundle:
    """
    由标准骨架模板 JSON 构建比对包。

    Args:
        template: {"fps", "aspect", "frames": [{"t", "landmarks"}]}

    Returns:
        TemplateBundle
    """
    frames = [landmarks_to_array(f["landmarks"]) for f in template["frames"]]
    times = [float(f["t"]) for f in template["frames"]]
    aspect = template.get("aspect") or None
    lite = [
        {"t": f["t"], "landmarks": [[round(float(p[0]), 3), round(float(p[1]), 3)] for p in f["landmarks"]]}
        for f in template["frames"]
    ]
    return TemplateBundle(
        frames=frames,
        times=times,
        feats=template_features(frames, aspect),
        aspect=aspect,
        fps=float(template.get("fps") or 10.0),
        lite_frames=lite,
    )

