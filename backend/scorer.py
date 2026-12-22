"""四维评分引擎：技术与技巧 / 韵律 / 艺术表现力 / 综合表现力。

评分流程：
1. 双方关键点归一化（消除身高、站位差异）；
2. DTW 对齐时间轴（消除速度快慢差异）；
3. 逐对齐帧计算 肢体余弦相似度 + 关节角误差 → 技术分；
4. 动作能量序列互相关 → 韵律分；
5. 肢体活动幅度比 + 平滑度比 → 艺术表现力；
6. 完成度加权 → 综合分，并生成 Top-N 中文改进建议。
"""
import numpy as np

from dtw import dtw_alignment
from pose_utils import (
    JOINTS,
    LEFT_ANKLE,
    LEFT_WRIST,
    RIGHT_ANKLE,
    RIGHT_WRIST,
    joint_angles,
    limb_vectors,
    movement_energy,
    normalize_pose,
)

# 各维度在总分中的权重
W_TECHNIQUE, W_RHYTHM, W_ART, W_COMPLETION = 0.40, 0.30, 0.20, 0.10


def _grade(total):
    """根据总分返回中文等级。

    Args:
        total: 0~100 总分。

    Returns:
        等级字符串。
    """
    if total >= 90:
        return "优秀"
    if total >= 75:
        return "良好"
    if total >= 60:
        return "及格"
    return "需努力"


def frame_similarity(user_lm, teacher_lm, user_aspect=None, teacher_aspect=None):
    """单帧相似度比对。

    Args:
        user_lm: (33, 4) 学员关键点。
        teacher_lm: (33, 4) 示范关键点。
        user_aspect: 学员画面宽高比。
        teacher_aspect: 示范画面宽高比。

    Returns:
        (sim, limb_cos, angle_err):
            sim: 0~1 综合相似度；
            limb_cos: (8,) 各肢体向量余弦值；
            angle_err: (8,) 各关节角误差（弧度）。
    """
    un = normalize_pose(user_lm, user_aspect)
    tn = normalize_pose(teacher_lm, teacher_aspect)
    uv, tv = limb_vectors(un), limb_vectors(tn)
    limb_cos = np.clip(np.sum(uv * tv, axis=1), -1.0, 1.0)
    sim = float((limb_cos.mean() + 1.0) / 2.0)  # [-1,1] -> [0,1]
    angle_err = np.abs(joint_angles(un) - joint_angles(tn))
    return sim, limb_cos, angle_err


def template_features(teacher_frames, aspect=None):
    """预计算示范序列特征，供实时比对与完整评估复用。

    Args:
        teacher_frames: [(33, 4), ...] 示范关键点序列。
        aspect: 示范画面宽高比，用于等比例归一化。

    Returns:
        dict: {"vecs": (T,24) 单位肢体向量展平, "angles": (T,8) 关节角,
               "norms": (T,33,3) 归一化姿态}。
    """
    norms = np.asarray([normalize_pose(f, aspect) for f in teacher_frames])
    vecs = np.asarray([limb_vectors(p).reshape(-1) for p in norms])  # 8*3=24
    angles = np.asarray([joint_angles(p) for p in norms])
    return {"vecs": vecs, "angles": angles, "norms": norms}


def realtime_match(user_lm, tpl_feats, center_idx, search=6, aspect=None):
    """实时比对：在示范序列 center_idx ± search 范围内找最相似帧。

    学员跟着示范视频同步练习，当前时刻应对应示范的同一进度附近，
    小窗口搜索即可容忍少量抢拍/慢拍，避免每帧都跑完整 DTW。

    Args:
        user_lm: (33, 4) 当前学员关键点。
        tpl_feats: template_features 的返回结果。
        center_idx: 按练习时长推算的示范帧索引。
        search: 前后搜索帧数。
        aspect: 学员画面宽高比，用于等比例归一化。

    Returns:
        (sim, angle_err, best_idx, limb_cos):
            sim: 0~1 综合相似度；
            angle_err: (8,) 该帧关节角误差（弧度）；
            best_idx: 匹配到的示范帧索引；
            limb_cos: (8,) 各肢体方向夹角余弦，供前端分段染色。
    """
    un = normalize_pose(user_lm, aspect)
    uv = limb_vectors(un).reshape(-1)  # 每个肢体向量都是单位向量
    ua = joint_angles(un)

    n = len(tpl_feats["vecs"])
    lo = max(0, center_idx - search)
    hi = min(n, center_idx + search + 1)
    cand = tpl_feats["vecs"][lo:hi]
    if len(cand) == 0:
        return 0.0, np.full(8, np.pi), center_idx, np.zeros(8)
    # 展平后点积 / 8 = 各肢体余弦均值（每条肢体向量模长为 1）
    sims = (cand @ uv) / 8.0
    best = int(np.argmax(sims))
    best_idx = lo + best
    sim = float((sims[best] + 1.0) / 2.0)
    angle_err = np.abs(ua - tpl_feats["angles"][best_idx])
    # 逐肢体余弦：与最佳示范帧的对应肢体向量做点积
    limb_cos = np.sum(
        uv.reshape(8, 3) * tpl_feats["vecs"][best_idx].reshape(8, 3), axis=1
    )
    return sim, angle_err, best_idx, limb_cos


def _sequence_duration(times, frame_count):
    """用时间戳估算序列时长；没有时间戳时退回帧数。"""
    if times is not None and len(times) >= 2:
        return max(float(times[-1]) - float(times[0]), 1e-6)
    return float(max(frame_count, 1))


def rhythm_score(user_norms, teacher_norms, unfinished=False):
    """韵律分：学员与示范「动作能量」序列的归一化互相关峰值。

    双方都跳完时把两条曲线拉到同一长度，容忍快慢差异。
    学员明显提前结束时只比较重叠前缀，避免短序列被拉长后节拍错位。

    Args:
        user_norms: (T1, 33, 3) 学员归一化序列。
        teacher_norms: (T2, 33, 3) 示范归一化序列。
        unfinished: 学员时长明显短于示范时为 True。

    Returns:
        0~100 韵律分。
    """
    ue, te = movement_energy(user_norms), movement_energy(teacher_norms)
    if len(ue) < 4 or len(te) < 4:
        return 60.0
    ue = (ue - ue.mean()) / (ue.std() + 1e-9)
    te = (te - te.mean()) / (te.std() + 1e-9)
    if unfinished:
        L = min(len(ue), len(te))
        uu = np.interp(np.linspace(0, len(ue) - 1, L), np.arange(len(ue)), ue)
        tt = te[:L] if len(te) >= L else np.interp(
            np.linspace(0, len(te) - 1, L), np.arange(len(te)), te
        )
        if np.std(uu) < 1e-8 or np.std(tt) < 1e-8:
            return 60.0
        corr = float(np.corrcoef(uu, tt)[0, 1])
        return float(np.clip((corr + 1.0) / 2.0, 0.0, 1.0) * 100.0)

    L = max(len(ue), len(te))
    uu = np.interp(np.linspace(0, len(ue) - 1, L), np.arange(len(ue)), ue)
    tt = np.interp(np.linspace(0, len(te) - 1, L), np.arange(len(te)), te)
    corr = np.correlate(uu, tt, mode="full") / L
    mid = L - 1
    max_lag = max(L // 4, 2)
    peak = float(np.max(corr[mid - max_lag: mid + max_lag + 1]))
    return float(np.clip(peak, 0.0, 1.0) * 100.0)


def art_score(user_norms, teacher_norms):
    """艺术表现力分：四肢活动幅度比 + 动作平滑度比。

    Args:
        user_norms: (T1, 33, 3) 学员归一化序列。
        teacher_norms: (T2, 33, 3) 示范归一化序列。

    Returns:
        0~100 艺术分。
    """
    ids = [LEFT_WRIST, RIGHT_WRIST, LEFT_ANKLE, RIGHT_ANKLE]

    def _amplitude(norms):
        """计算四肢关键点的空间活动范围总和。"""
        pts = norms[:, ids, :]  # (T, 4, 3)
        span = pts.max(axis=0) - pts.min(axis=0)
        return float(np.linalg.norm(span, axis=1).sum())

    def _smoothness(norms):
        """计算平均加加速度（jerk），越小越平滑。"""
        if len(norms) < 3:
            return 1.0
        jerk = np.diff(norms, n=2, axis=0)
        return float(np.linalg.norm(jerk, axis=(1, 2)).mean())

    ua, ta = _amplitude(user_norms), _amplitude(teacher_norms)
    amp_ratio = min(ua, ta) / max(ua, ta, 1e-6)
    us, ts = _smoothness(user_norms), _smoothness(teacher_norms)
    smooth_ratio = min(us, ts) / max(us, ts, 1e-6)
    return float(np.clip(0.6 * amp_ratio + 0.4 * smooth_ratio, 0.0, 1.0) * 100.0)


def build_suggestions(angle_errs, rhythm, completion):
    """根据关节角平均误差生成 Top-3 中文改进建议。

    Args:
        angle_errs: (L, 8) 对齐后各关节角误差（弧度）。
        rhythm: 韵律分。
        completion: 完成度 0~1。

    Returns:
        建议文本列表。
    """
    suggestions = []
    mean_err = angle_errs.mean(axis=0)
    for idx in np.argsort(mean_err)[::-1][:3]:
        deg = float(np.degrees(mean_err[idx]))
        if deg < 8.0:
            continue
        suggestions.append(f"{JOINTS[idx][3]}角度平均偏差约 {deg:.0f}°，练习时注意该部位动作到位")
    if rhythm < 65:
        suggestions.append("动作节奏与示范不够同步，建议跟着音乐节拍练习")
    if completion < 0.8:
        suggestions.append("练习时长不足示范的 80%，建议完成完整动作组合")
    if not suggestions:
        suggestions.append("动作完成度很好，继续保持！")
    return suggestions


def evaluate_sequence(
    user_frames, teacher_frames, user_aspect=None, teacher_aspect=None,
    user_times=None, teacher_times=None,
):
    """完整序列评估：DTW 对齐后生成四维评分报告。

    Args:
        user_frames: [(33, 4), ...] 学员关键点序列。
        teacher_frames: [(33, 4), ...] 示范关键点序列。
        user_aspect: 学员画面宽高比。
        teacher_aspect: 示范画面宽高比。
        user_times: 学员每帧时间戳（秒）；有则用时长比计算完成度。
        teacher_times: 示范每帧时间戳（秒）。

    Returns:
        报告 dict（总分、等级、四维分、建议等）。
    """
    if len(user_frames) < 5 or len(teacher_frames) < 5:
        return {
            "total": 0.0, "grade": "需努力",
            "dims": {"technique": 0.0, "rhythm": 0.0, "art": 0.0, "overall": 0.0},
            "completion": 0.0, "dtw_distance": 0.0,
            "suggestions": ["有效动作帧太少，请确保全身入镜并完整跳一遍"],
            "user_frames": len(user_frames), "teacher_frames": len(teacher_frames),
        }

    # 1) 特征序列 + DTW 对齐
    u_feats = template_features(user_frames, user_aspect)
    t_feats = template_features(teacher_frames, teacher_aspect)
    dist, path = dtw_alignment(u_feats["vecs"], t_feats["vecs"])
    if not path:
        return {
            "total": 0.0, "grade": "需努力",
            "dims": {"technique": 0.0, "rhythm": 0.0, "art": 0.0, "overall": 0.0},
            "completion": 0.0, "dtw_distance": 0.0,
            "suggestions": ["动作序列无法对齐，请重新完整跳一遍"],
            "user_frames": len(user_frames), "teacher_frames": len(teacher_frames),
        }

    # 2) 技术分：对齐帧上的肢体余弦 + 关节角误差
    sims, angle_errs = [], []
    for i, j in path:
        cos = float(np.clip(np.dot(u_feats["vecs"][i], t_feats["vecs"][j]) / 8.0, -1.0, 1.0))
        sims.append((cos + 1.0) / 2.0)
        angle_errs.append(np.abs(u_feats["angles"][i] - t_feats["angles"][j]))
    sims = np.asarray(sims)
    angle_errs = np.asarray(angle_errs)  # (L, 8)
    angle_score = float(np.mean(np.clip(1.0 - angle_errs / (np.pi / 2), 0.0, 1.0)))
    technique = 100.0 * (0.6 * float(sims.mean()) + 0.4 * angle_score)

    # 3) 韵律 / 艺术 / 完成度
    user_dur = _sequence_duration(user_times, len(user_frames))
    teacher_dur = _sequence_duration(teacher_times, len(teacher_frames))
    completion = min(1.0, user_dur / teacher_dur)
    rhythm = rhythm_score(
        u_feats["norms"], t_feats["norms"], unfinished=completion < 0.85,
    )
    art = art_score(u_feats["norms"], t_feats["norms"])

    # 4) 综合加权
    total = (
        W_TECHNIQUE * technique
        + W_RHYTHM * rhythm
        + W_ART * art
        + W_COMPLETION * (100.0 * completion)
    )

    return {
        "total": round(total, 1),
        "grade": _grade(total),
        "dims": {
            "technique": round(technique, 1),
            "rhythm": round(rhythm, 1),
            "art": round(art, 1),
            "overall": round(100.0 * completion, 1),
        },
        "completion": round(completion, 3),
        "dtw_distance": round(dist, 3),
        "suggestions": build_suggestions(angle_errs, rhythm, completion),
        "user_frames": len(user_frames),
        "teacher_frames": len(teacher_frames),
    }
