"""伴学评分口径：四项指标定义、单帧指标计算与评语（实时比对与正式报告共用）。

四项指标与权重：动作准确度 40% / 节奏同步 30% / 肢体舒展 20% / 重心稳定 10%。
"""
from dataclasses import dataclass
from typing import Dict, List, Tuple

import numpy as np

from app.algorithms.pose_utils import (
    LEFT_ANKLE,
    LEFT_WRIST,
    RIGHT_ANKLE,
    RIGHT_WRIST,
)
from app.core.enums import ProblemType, Severity


@dataclass(frozen=True)
class Dimension:
    """评价维度。"""

    key: str
    name: str
    weight: float


DIMENSIONS: Tuple[Dimension, ...] = (
    Dimension("accuracy", "动作准确度", 0.40),
    Dimension("rhythm", "节奏同步", 0.30),
    Dimension("extension", "肢体舒展", 0.20),
    Dimension("stability", "重心稳定", 0.10),
)

ARM_ENDS = (LEFT_WRIST, RIGHT_WRIST)
LEG_ENDS = (LEFT_ANKLE, RIGHT_ANKLE)

# 2D 关节角偏差方向对应的纠正建议：键为 pose_utils.JOINTS 中的关节名，值为（学员角度偏大, 偏小）
JOINT_ADVICE: Dict[str, Tuple[str, str]] = {
    "左肘": ("左臂伸得过直，按示范保持屈肘", "左臂弯曲过多，手臂再伸展到位"),
    "右肘": ("右臂伸得过直，按示范保持屈肘", "右臂弯曲过多，手臂再伸展到位"),
    "左膝": ("左膝伸得过直，注意按示范屈膝", "左膝弯曲过度，注意膝盖发力站稳"),
    "右膝": ("右膝伸得过直，注意按示范屈膝", "右膝弯曲过度，注意膝盖发力站稳"),
    "左肩": ("左臂抬得比示范高，注意控制高度", "左臂抬得不够高，注意向外打开"),
    "右肩": ("右臂抬得比示范高，注意控制高度", "右臂抬得不够高，注意向外打开"),
    "左髋": ("左腿抬得不够或身体过直，注意髋部折叠", "左腿抬腿或俯身幅度过大，注意控制"),
    "右髋": ("右腿抬得不够或身体过直，注意髋部折叠", "右腿抬腿或俯身幅度过大，注意控制"),
}

PROBLEM_ADVICE: Dict[ProblemType, str] = {
    ProblemType.INSUFFICIENT_AMPLITUDE: "动作幅度偏小，练习时把四肢充分伸展到示范的位置",
    ProblemType.RHYTHM_FAST: "动作比示范快，跟着示范节拍数拍练习，不要抢拍",
    ProblemType.RHYTHM_SLOW: "动作比示范慢，先熟悉动作顺序，再跟示范原速练习",
    ProblemType.UNSTABLE_BALANCE: "重心不稳，收紧核心、双脚踩实后再做动作",
}


def weighted_total(scores: Dict[str, float]) -> float:
    """
    按维度权重计算总分。

    Args:
        scores: {维度 key: 0~100 分}

    Returns:
        加权总分（未取整）
    """
    return float(sum(d.weight * float(scores.get(d.key, 0.0)) for d in DIMENSIONS))


def accuracy_from_similarity(sim: float, angle_err: np.ndarray) -> float:
    """
    动作准确度：肢体方向相似度 60% + 关节角误差 40%。

    Args:
        sim: 0~1 肢体余弦相似度
        angle_err: (8,) 关节角误差（弧度）

    Returns:
        0~100 分
    """
    angle_score = float(np.mean(np.clip(1.0 - np.asarray(angle_err) / (np.pi / 2), 0.0, 1.0)))
    return 100.0 * (0.6 * float(sim) + 0.4 * angle_score)


def reach(norm: np.ndarray, ends: Tuple[int, ...]) -> float:
    """
    四肢末端到髋部中心的平均距离（归一化姿态已以髋部中心为原点、躯干长为尺度）。

    Args:
        norm: (33, 3) 归一化姿态
        ends: 末端关键点索引

    Returns:
        平均伸展距离
    """
    return float(np.mean([np.linalg.norm(norm[i, :2]) for i in ends]))


def extension_ratio(user_norm: np.ndarray, tpl_norm: np.ndarray) -> Tuple[float, float, float]:
    """
    学员相对示范的伸展比例。

    Returns:
        (整体比例, 手臂比例, 腿部比例)，1 表示与示范一致
    """
    ua, ta = reach(user_norm, ARM_ENDS), reach(tpl_norm, ARM_ENDS)
    ul, tl = reach(user_norm, LEG_ENDS), reach(tpl_norm, LEG_ENDS)
    arm = ua / max(ta, 1e-6)
    leg = ul / max(tl, 1e-6)
    overall = (ua + ul) / max(ta + tl, 1e-6)
    return float(overall), float(arm), float(leg)


def extension_score(ratio: float) -> float:
    """伸展比例 → 0~100 分：≥0.95 满分，0.4 及以下 0 分；超出示范不扣分。"""
    return float(np.clip((ratio - 0.4) / 0.55, 0.0, 1.0) * 100.0)


def balance_offset(norm: np.ndarray) -> float:
    """
    重心水平偏移：髋部中心相对双脚中点的水平距离（躯干长度为单位）。

    Args:
        norm: (33, 3) 归一化姿态（原点为髋部中心）

    Returns:
        有符号偏移量
    """
    mid_ankle_x = (norm[LEFT_ANKLE, 0] + norm[RIGHT_ANKLE, 0]) / 2.0
    return float(-mid_ankle_x)


def stability_from_offset_diff(diff: float) -> float:
    """重心偏移差 → 0~100 分：差 0 满分，差 0.5 个躯干长及以上 0 分。"""
    return float(np.clip(1.0 - abs(diff) / 0.5, 0.0, 1.0) * 100.0)


def rhythm_from_offset(offset_sec: float, window_sec: float) -> float:
    """实时节奏：匹配到的示范进度与应有进度的时间差 → 0~100 分。"""
    return float(np.clip(1.0 - abs(offset_sec) / max(window_sec, 1e-3), 0.0, 1.0) * 100.0)


def comment_for(key: str, score: float) -> str:
    """
    分项评语。

    Args:
        key: 维度 key
        score: 0~100 分

    Returns:
        中文评语
    """
    level = 0 if score >= 85 else (1 if score >= 70 else (2 if score >= 55 else 3))
    texts = {
        "accuracy": (
            "动作形态与示范高度一致", "主要动作基本到位，个别关节角度仍有偏差",
            "多处关节角度与示范存在明显差异", "动作形态与示范差距较大，建议分解练习",
        ),
        "rhythm": (
            "节奏与示范同步良好", "整体节奏基本跟上，局部有抢拍或拖拍",
            "节奏与示范同步性一般，需加强数拍练习", "节奏明显脱节，建议先放慢跟练",
        ),
        "extension": (
            "肢体舒展充分，动作幅度到位", "动作幅度略小于示范",
            "肢体伸展不足，动作显得拘谨", "动作幅度明显偏小，需加强伸展",
        ),
        "stability": (
            "重心稳定，控制良好", "重心整体平稳，个别动作有晃动",
            "重心控制一般，转换动作时偏移明显", "重心不稳，建议加强核心与下肢力量",
        ),
    }
    return texts.get(key, ("", "", "", ""))[level]


def build_dimensions(scores: Dict[str, float]) -> List[Dict[str, object]]:
    """组装报告分项：名称、权重、得分、评语。"""
    return [
        {
            "key": d.key,
            "name": d.name,
            "weight": d.weight,
            "score": round(float(scores.get(d.key, 0.0)), 1),
            "comment": comment_for(d.key, float(scores.get(d.key, 0.0))),
        }
        for d in DIMENSIONS
    ]


def severity_by_thresholds(value: float, severe: float, moderate: float) -> Severity:
    """按阈值判定严重程度（value 越大越严重）。"""
    if value >= severe:
        return Severity.SEVERE
    if value >= moderate:
        return Severity.MODERATE
    return Severity.MINOR


def format_mmss(seconds: float) -> str:
    """秒数 → mm:ss。"""
    total = max(0, int(round(float(seconds))))
    return f"{total // 60:02d}:{total % 60:02d}"


def make_problem(
    start: float,
    end: float,
    part: str,
    problem_type: ProblemType,
    severity: Severity,
    description: str,
    suggestion: str,
    magnitude: float = 1.0,
) -> Dict[str, object]:
    """
    组装一条问题动作明细。

    Args:
        magnitude: 相对严重阈值的偏差倍数，仅用于筛选排序，不输出
    """
    duration = max(float(end) - float(start), 0.0)
    return {
        "_impact": float(magnitude) * (0.5 + min(duration, 3.0) / 3.0),
        "time": format_mmss(start),
        "start_sec": round(float(start), 2),
        "end_sec": round(float(end), 2),
        "part": part,
        "problem_type": problem_type.value,
        "problem_type_label": problem_type.label,
        "severity": severity.value,
        "severity_label": severity.label,
        "description": description,
        "suggestion": suggestion,
    }


def sort_problems(problems: List[Dict[str, object]]) -> List[Dict[str, object]]:
    """按严重程度（严重 > 中等 > 轻微）排序，同级按时间先后。"""
    return sorted(problems, key=lambda p: (Severity(p["severity"]).rank, float(p["start_sec"])))


def select_problems(
    problems: List[Dict[str, object]],
    limit: int,
    dedup_sec: float = 3.0,
    bucket_sec: float = 5.0,
    per_bucket: int = 2,
) -> List[Dict[str, object]]:
    """
    从候选问题中挑选展示条目：按严重程度、影响度优先，同部位同类型在 dedup_sec 内只保留一条，
    每 bucket_sec 时间段最多 per_bucket 条，使明细分布到整段练习；结果按 sort_problems 排序并去掉内部字段。

    Args:
        problems: 候选问题（make_problem 的结果）
        limit: 最多条数

    Returns:
        展示用问题列表
    """
    ranked = sorted(problems, key=lambda p: (Severity(p["severity"]).rank, -float(p.get("_impact", 1.0))))
    chosen: List[Dict[str, object]] = []
    buckets: Dict[int, int] = {}

    def duplicated(p: Dict[str, object]) -> bool:
        return any(
            q["part"] == p["part"] and q["problem_type"] == p["problem_type"]
            and abs(float(q["start_sec"]) - float(p["start_sec"])) < dedup_sec
            for q in chosen
        )

    for p in ranked:
        bucket = int(float(p["start_sec"]) // bucket_sec)
        if len(chosen) >= limit or duplicated(p) or buckets.get(bucket, 0) >= per_bucket:
            continue
        buckets[bucket] = buckets.get(bucket, 0) + 1
        chosen.append(p)
    for p in ranked:
        if len(chosen) >= limit:
            break
        if not any(p is q for q in chosen) and not duplicated(p):
            chosen.append(p)
    return [{k: v for k, v in p.items() if not k.startswith("_")} for p in sort_problems(chosen)]
