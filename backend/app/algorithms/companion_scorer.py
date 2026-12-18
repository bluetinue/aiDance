"""伴学正式评分（2D）：DTW 对齐后计算四项指标、问题动作明细与改进建议。"""
from typing import Dict, List, Sequence, Tuple

import numpy as np

from app.algorithms import companion_metrics as cm
from app.algorithms.dtw import dtw_alignment
from app.algorithms.pose_utils import (
    JOINTS,
    LEFT_HIP,
    LEFT_SHOULDER,
    RIGHT_HIP,
    RIGHT_SHOULDER,
    mirror_landmarks,
    movement_energy,
)
from app.algorithms.scorer import template_features
from app.core.enums import ProblemType, Severity

_SIDE_SWAP = str.maketrans({"左": "右", "右": "左"})

ANGLE_ALERT_DEG = 20.0
AMPLITUDE_ALERT_RATIO = 0.75
BALANCE_ALERT_DIFF = 0.30
FAST_SLOPE, SLOW_SLOPE = 1.35, 0.74
MIN_SEGMENT_SEC = 0.5
# 髋部晃动比示范多出该值（躯干长/帧²）时晃动分记 0
JITTER_EXCESS_FULL = 0.08
MAX_PROBLEMS = 12
ENERGY_HZ = 10.0
ENERGY_SMOOTH_SEC = 0.5
ENERGY_MAX_LAG_SEC = 3.0
ENERGY_MIN_OVERLAP_SEC = 2.0
# 能量曲线相关系数 ≤ FLOOR 记 0，≥ FLOOR + SPAN 记满分（真人跟练通常在 0.3~0.6）
ENERGY_CORR_FLOOR, ENERGY_CORR_SPAN = 0.05, 0.5


class InsufficientSkeletonError(ValueError):
    """有效骨骼帧不足，无法评分。"""


def _smooth(x: np.ndarray, win: int = 5) -> np.ndarray:
    """滑动平均（按列）。"""
    if len(x) < win:
        return x
    kernel = np.ones(win) / win
    if x.ndim == 1:
        return np.convolve(x, kernel, mode="same")
    return np.stack([np.convolve(x[:, k], kernel, mode="same") for k in range(x.shape[1])], axis=1)


def _segments(mask: np.ndarray, times: np.ndarray, min_sec: float) -> List[Tuple[int, int]]:
    """找出 mask 连续为真且持续时间不少于 min_sec 的区间（含首尾下标）。"""
    out: List[Tuple[int, int]] = []
    i, n = 0, len(mask)
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and mask[j + 1]:
            j += 1
        if times[j] - times[i] >= min_sec:
            out.append((i, j))
        i = j + 1
    return out


def _torso_scale(lm: np.ndarray, aspect: float) -> float:
    """原始图像坐标下的躯干长度（x 按宽高比换算到 y 的尺度）。"""
    k = aspect if aspect and aspect > 0 else 1.0
    sh = np.array([(lm[LEFT_SHOULDER, 0] + lm[RIGHT_SHOULDER, 0]) / 2 * k, (lm[LEFT_SHOULDER, 1] + lm[RIGHT_SHOULDER, 1]) / 2])
    hp = np.array([(lm[LEFT_HIP, 0] + lm[RIGHT_HIP, 0]) / 2 * k, (lm[LEFT_HIP, 1] + lm[RIGHT_HIP, 1]) / 2])
    return float(max(np.linalg.norm(sh - hp), 1e-3))


def _hip_jitter(frames: Sequence[np.ndarray], aspect: float) -> float:
    """髋部中心轨迹的平均二阶差分（以躯干长为单位），衡量晃动程度。"""
    if len(frames) < 3:
        return 0.0
    k = aspect if aspect and aspect > 0 else 1.0
    pts = []
    for lm in frames:
        scale = _torso_scale(lm, aspect)
        pts.append([(lm[LEFT_HIP, 0] + lm[RIGHT_HIP, 0]) / 2 * k / scale, (lm[LEFT_HIP, 1] + lm[RIGHT_HIP, 1]) / 2 / scale])
    acc = np.diff(np.asarray(pts), n=2, axis=0)
    return float(np.linalg.norm(acc, axis=1).mean())


def _energy_curve(norms: np.ndarray, times: np.ndarray) -> np.ndarray:
    """动作能量曲线：按时间戳重采样到固定频率并滑动平均，压住逐帧关键点噪声。"""
    energy = movement_energy(norms)
    mid_t = (times[1:] + times[:-1]) / 2.0
    grid = np.arange(mid_t[0], mid_t[-1], 1.0 / ENERGY_HZ)
    if len(grid) < 2:
        return grid
    curve = np.interp(grid, mid_t, energy)
    win = max(int(ENERGY_SMOOTH_SEC * ENERGY_HZ), 1)
    return np.convolve(curve, np.ones(win) / win, mode="same")


def _energy_sync(user_norms: np.ndarray, user_times: np.ndarray, tpl_norms: np.ndarray, tpl_times: np.ndarray) -> float:
    """
    动作能量同步度：两条能量曲线在 ±ENERGY_MAX_LAG_SEC 内的最大皮尔逊相关，映射到 0~1。

    Returns:
        0~1；样本过短时返回 0.6
    """
    a, b = _energy_curve(user_norms, user_times), _energy_curve(tpl_norms, tpl_times)
    min_len = int(ENERGY_MIN_OVERLAP_SEC * ENERGY_HZ)
    if len(a) < min_len or len(b) < min_len:
        return 0.6
    best = -1.0
    max_lag = int(ENERGY_MAX_LAG_SEC * ENERGY_HZ)
    for lag in range(-max_lag, max_lag + 1):
        x, y = (a[lag:], b) if lag >= 0 else (a, b[-lag:])
        n = min(len(x), len(y))
        if n < min_len:
            continue
        xs, ys = x[:n], y[:n]
        if xs.std() < 1e-9 or ys.std() < 1e-9:
            continue
        best = max(best, float(np.corrcoef(xs, ys)[0, 1]))
    return float(np.clip((best - ENERGY_CORR_FLOOR) / ENERGY_CORR_SPAN, 0.0, 1.0))


def _time_mapping(ui: np.ndarray, ti: np.ndarray, ut_all: np.ndarray, tt_all: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    把 DTW 路径压成「每个学员帧对应一个示范时间」，并去掉首尾帧上的堆叠
    （学员提前结束 / 晚开始时，DTW 会把剩余示范帧全部挂在首尾帧上，造成假的节奏异常）。

    Returns:
        (学员时间, 对应示范时间)
    """
    users = np.unique(ui)
    mapped = np.array([np.median(tt_all[ti[ui == u]]) for u in users])
    keep = (users != ui[0]) & (users != ui[-1])
    if keep.sum() >= 4:
        users, mapped = users[keep], mapped[keep]
    return ut_all[users], mapped


def _angle_problems(err_deg: np.ndarray, diff_deg: np.ndarray, ut: np.ndarray) -> List[Dict[str, object]]:
    """关节角度偏差区间。"""
    problems: List[Dict[str, object]] = []
    err_s = _smooth(err_deg)
    for k, (_, _, _, name) in enumerate(JOINTS):
        for i, j in _segments(err_s[:, k] > ANGLE_ALERT_DEG, ut, MIN_SEGMENT_SEC):
            peak = float(np.max(err_deg[i:j + 1, k]))
            bigger = float(np.mean(diff_deg[i:j + 1, k])) > 0
            big_txt, small_txt = cm.JOINT_ADVICE.get(name, ("与示范差异较大", "与示范差异较大"))
            problems.append(cm.make_problem(
                ut[i], ut[j], name, ProblemType.ANGLE_DEVIATION,
                cm.severity_by_thresholds(peak, 45.0, 30.0),
                f"{name}角度与示范相差约 {peak:.0f}°（{'偏大' if bigger else '偏小'}）",
                big_txt if bigger else small_txt,
                magnitude=peak / 45.0,
            ))
    return problems


def _amplitude_problems(arm: np.ndarray, leg: np.ndarray, ut: np.ndarray) -> List[Dict[str, object]]:
    """动作幅度不足区间（手臂、腿部分别判定）。"""
    problems: List[Dict[str, object]] = []
    for part, ratio in (("手臂", _smooth(arm)), ("腿部", _smooth(leg))):
        for i, j in _segments(ratio < AMPLITUDE_ALERT_RATIO, ut, MIN_SEGMENT_SEC):
            low = float(np.min(ratio[i:j + 1]))
            problems.append(cm.make_problem(
                ut[i], ut[j], part, ProblemType.INSUFFICIENT_AMPLITUDE,
                cm.severity_by_thresholds(1.0 - low, 0.5, 0.35),
                f"{part}伸展幅度仅达到示范的 {low * 100:.0f}%",
                cm.PROBLEM_ADVICE[ProblemType.INSUFFICIENT_AMPLITUDE],
                magnitude=(1.0 - low) / 0.5,
            ))
    return problems


def _rhythm_problems(ut: np.ndarray, tt: np.ndarray) -> List[Dict[str, object]]:
    """局部节奏偏快 / 偏慢：每 1 秒窗口内示范进度与学员进度之比（输入为 _time_mapping 的结果）。"""
    if len(ut) < 4 or ut[-1] - ut[0] < 1.0:
        return []
    starts = np.arange(ut[0], ut[-1] - 0.5, 0.5)
    slopes, centers = [], []
    for s in starts:
        sel = (ut >= s) & (ut <= s + 1.0)
        if sel.sum() < 3:
            continue
        du = ut[sel][-1] - ut[sel][0]
        dt = tt[sel][-1] - tt[sel][0]
        if du <= 1e-3:
            continue
        slopes.append(dt / du)
        centers.append(s)
    if not slopes:
        return []
    slopes_arr, centers_arr = np.asarray(slopes), np.asarray(centers)
    problems: List[Dict[str, object]] = []
    for ptype, mask in (
        (ProblemType.RHYTHM_FAST, slopes_arr > FAST_SLOPE),
        (ProblemType.RHYTHM_SLOW, slopes_arr < SLOW_SLOPE),
    ):
        for i, j in _segments(mask, centers_arr, 0.0):
            seg = slopes_arr[i:j + 1]
            dev = float(np.max(np.abs(np.log(np.clip(seg, 1e-3, None)))))
            pct = abs(float(np.mean(seg)) - 1.0) * 100
            problems.append(cm.make_problem(
                centers_arr[i], centers_arr[j] + 1.0, "整体", ptype,
                cm.severity_by_thresholds(dev, 0.6, 0.4),
                f"该段动作比示范{'快' if ptype == ProblemType.RHYTHM_FAST else '慢'}约 {pct:.0f}%",
                cm.PROBLEM_ADVICE[ptype],
                magnitude=dev / 0.6,
            ))
    return problems


def _balance_problems(diff: np.ndarray, ut: np.ndarray) -> List[Dict[str, object]]:
    """重心偏移区间。"""
    problems: List[Dict[str, object]] = []
    d = _smooth(np.abs(diff))
    for i, j in _segments(d > BALANCE_ALERT_DIFF, ut, MIN_SEGMENT_SEC):
        peak = float(np.max(d[i:j + 1]))
        problems.append(cm.make_problem(
            ut[i], ut[j], "重心", ProblemType.UNSTABLE_BALANCE,
            cm.severity_by_thresholds(peak, 0.6, 0.45),
            f"重心相对示范偏移约 {peak:.2f} 个躯干长度",
            cm.PROBLEM_ADVICE[ProblemType.UNSTABLE_BALANCE],
            magnitude=peak / 0.6,
        ))
    return problems


def build_suggestions(problems: List[Dict[str, object]], scores: Dict[str, float], limit: int = 4) -> List[str]:
    """
    汇总改进建议：先按问题出现的部位与类型聚合，再补充低分维度建议。

    Args:
        problems: 已排序的问题动作明细
        scores: 四项得分
        limit: 建议条数上限

    Returns:
        建议文本列表
    """
    groups: Dict[Tuple[str, str], List[Dict[str, object]]] = {}
    for p in problems:
        groups.setdefault((str(p["part"]), str(p["problem_type"])), []).append(p)
    ranked = sorted(
        groups.values(),
        key=lambda g: (min(Severity(x["severity"]).rank for x in g), -len(g)),
    )
    out: List[str] = []
    for g in ranked:
        first = g[0]
        times = "、".join(str(x["time"]) for x in g[:3])
        out.append(f"{first['part']}{first['problem_type_label']}（{times} 等 {len(g)} 处）：{first['suggestion']}")
        if len(out) >= limit:
            return out
    for d in cm.DIMENSIONS:
        if len(out) >= limit:
            break
        if scores.get(d.key, 100.0) < 70:
            out.append(f"{d.name}得分偏低：{cm.comment_for(d.key, scores[d.key])}")
    if not out:
        out.append("整体完成度很好，保持当前练习节奏，可尝试提高动作表现力")
    return out


def evaluate_practice(
    user_frames: Sequence[np.ndarray],
    user_times: Sequence[float],
    teacher_frames: Sequence[np.ndarray],
    teacher_times: Sequence[float],
    user_aspect: float,
    teacher_aspect: float,
    sampled_frames: int,
    teacher_duration: float,
) -> Dict[str, object]:
    """
    学员练习正式评估。

    学员面对屏幕跟练时常与示范左右相反，因此原方向与镜像方向各评一次，取动作准确度高者；
    镜像时问题明细中的左右改回学员自身视角。

    Args:
        user_frames: 学员有效帧 (33, 4) 序列
        user_times: 学员有效帧时间戳（秒）
        teacher_frames: 示范标准骨架序列
        teacher_times: 示范帧时间戳（秒）
        user_aspect: 学员视频宽高比
        teacher_aspect: 示范视频宽高比
        sampled_frames: 学员视频抽帧总数（含未识别到人体的帧）
        teacher_duration: 任务示范时长（秒）

    Returns:
        {"scores", "total", "dimensions", "completion", "sample_frames", "problems", "suggestions", "mirrored"}

    Raises:
        InsufficientSkeletonError: 有效帧不足
    """
    if len(user_frames) < 5 or len(teacher_frames) < 5:
        raise InsufficientSkeletonError("有效骨骼帧不足")

    args = (user_times, teacher_frames, teacher_times, user_aspect, teacher_aspect, sampled_frames, teacher_duration)
    direct = _evaluate_oriented(list(user_frames), *args)
    mirrored = _evaluate_oriented([mirror_landmarks(lm) for lm in user_frames], *args)
    result = direct
    if mirrored["scores"]["accuracy"] > direct["scores"]["accuracy"]:
        result = mirrored
        result["problems"] = [_swap_problem_sides(p) for p in result["problems"]]
    result["mirrored"] = result is mirrored
    result["suggestions"] = build_suggestions(result["problems"], result["scores"])
    return result


def _swap_problem_sides(problem: Dict[str, object]) -> Dict[str, object]:
    """镜像评估后把问题明细中的「左 / 右」对调为学员自身视角。"""
    out = dict(problem)
    for key in ("part", "description", "suggestion"):
        out[key] = str(out[key]).translate(_SIDE_SWAP)
    return out


def _evaluate_oriented(
    user_frames: List[np.ndarray],
    user_times: Sequence[float],
    teacher_frames: Sequence[np.ndarray],
    teacher_times: Sequence[float],
    user_aspect: float,
    teacher_aspect: float,
    sampled_frames: int,
    teacher_duration: float,
) -> Dict[str, object]:
    """按给定方向的学员骨架完成一次评估（不含改进建议）。"""
    ut_all = np.asarray(user_times, dtype=np.float64)
    tt_all = np.asarray(teacher_times, dtype=np.float64)
    u_feats = template_features(list(user_frames), user_aspect or None)
    t_feats = template_features(list(teacher_frames), teacher_aspect or None)
    _, path = dtw_alignment(u_feats["vecs"], t_feats["vecs"])
    ui = np.array([p[0] for p in path])
    ti = np.array([p[1] for p in path])
    ut = ut_all[ui]

    # 动作准确度
    cos = np.clip(np.sum(u_feats["vecs"][ui] * t_feats["vecs"][ti], axis=1) / 8.0, -1.0, 1.0)
    sim = float(np.mean((cos + 1.0) / 2.0))
    signed = u_feats["angles"][ui] - t_feats["angles"][ti]
    angle_err = np.abs(signed)
    accuracy = cm.accuracy_from_similarity(sim, angle_err.mean(axis=0))

    # 节奏同步：动作能量互相关 60% + 整体速度一致性 40%
    corr = _energy_sync(u_feats["norms"], ut_all, t_feats["norms"], tt_all)
    map_ut, map_tt = _time_mapping(ui, ti, ut_all, tt_all)
    du, dt = map_ut[-1] - map_ut[0], map_tt[-1] - map_tt[0]
    tempo_ratio = dt / du if du > 1e-3 else 1.0
    tempo = float(np.clip(1.0 - 1.5 * abs(np.log(max(tempo_ratio, 1e-3))), 0.0, 1.0))
    rhythm = 100.0 * (0.6 * corr + 0.4 * tempo)

    # 肢体舒展
    ratios = np.array([cm.extension_ratio(u_feats["norms"][i], t_feats["norms"][j]) for i, j in zip(ui, ti, strict=True)])
    extension = cm.extension_score(float(np.median(ratios[:, 0])))

    # 重心稳定：重心偏移差 60% + 晃动程度 40%
    bal_diff = np.array([
        cm.balance_offset(u_feats["norms"][i]) - cm.balance_offset(t_feats["norms"][j]) for i, j in zip(ui, ti, strict=True)
    ])
    offset_part = cm.stability_from_offset_diff(float(np.mean(np.abs(bal_diff)))) / 100.0
    uj, tj = _hip_jitter(user_frames, user_aspect), _hip_jitter(teacher_frames, teacher_aspect)
    jitter_part = float(np.clip(1.0 - max(0.0, uj - tj) / JITTER_EXCESS_FULL, 0.0, 1.0))
    stability = 100.0 * (0.6 * offset_part + 0.4 * jitter_part)

    scores = {"accuracy": accuracy, "rhythm": rhythm, "extension": extension, "stability": stability}
    total = round(cm.weighted_total(scores), 1)

    # 有效动作完成度：学员覆盖示范时长的比例 × 有效识别帧占比
    covered = (ut_all[-1] - ut_all[0]) / max(teacher_duration, 1e-3)
    valid_ratio = len(user_frames) / max(sampled_frames, 1)
    completion = float(np.clip(min(covered, 1.0) * valid_ratio, 0.0, 1.0))

    problems = (
        _angle_problems(np.degrees(angle_err), np.degrees(signed), ut)
        + _amplitude_problems(ratios[:, 1], ratios[:, 2], ut)
        + _rhythm_problems(map_ut, map_tt)
        + _balance_problems(bal_diff, ut)
    )
    problems = cm.select_problems(problems, MAX_PROBLEMS)

    return {
        "scores": {k: round(float(v), 1) for k, v in scores.items()},
        "total": total,
        "dimensions": cm.build_dimensions(scores),
        "completion": round(completion, 3),
        "sample_frames": int(sampled_frames),
        "problems": problems,
    }
