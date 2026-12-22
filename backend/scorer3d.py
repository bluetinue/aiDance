"""基于 3D 关节角的评分器：技术/韵律/艺术/完成度 + 连续区间纠错。

与旧的 2D 版本相比，这里修掉了三个直接影响精度的问题：
1. 关节角在三维空间计算，不再把"前伸"和"抬手"混为一谈；
2. 分数映射按误差标定，避免全部挤在 90 分以上；
3. 纠错基于"连续超阈值区间"，不再单帧误报。
"""
import numpy as np

from dtw import dtw_alignment
from pose3d.joints import ANGLE_DEFS, PART_WEIGHTS, ROOT, THORAX, angle_names

W_TECHNIQUE, W_RHYTHM, W_ART, W_COMPLETION = 0.45, 0.25, 0.20, 0.10

# 角度误差 → 单关节得分（度, 分），按舞蹈教学经验标定
_ERR_TABLE_X = np.array([0.0, 5.0, 10.0, 20.0, 35.0, 60.0])
_ERR_TABLE_Y = np.array([100.0, 95.0, 88.0, 72.0, 48.0, 15.0])

# 纠错触发阈值：连续超过该角度且持续时间够长才提示
ERR_ALERT_DEG = 12.0
ERR_ALERT_SECONDS = 0.3

# 报告页骨架分级阈值（度）：绿 <10°，黄 10~25°，红 >25°
OVERLAY_OK_DEG, OVERLAY_WARN_DEG = 10.0, 25.0

# 骨架分段与关节角误差列的对应关系（列顺序同 angle_names）：
# 上臂看肩、前臂看肘、大腿看髋、小腿看膝；躯干取扭转/侧倾的较大值
_OVERLAY_SEG_COLS = [2, 0, 3, 1, 4, 6, 5, 7]

# 各关节偏差方向的建议措辞：键为关节名，值为（偏大, 偏小）
_ADVICE = {
    "左肘": ("注意不要过度收肘", "手臂再弯一些"),
    "右肘": ("注意不要过度收肘", "手臂再弯一些"),
    "左肩": ("手臂离身体太近，注意打开", "手臂抬得比示范高"),
    "右肩": ("手臂离身体太近，注意打开", "手臂抬得比示范高"),
    "左髋": ("抬腿幅度比示范大", "腿抬得不够高"),
    "右髋": ("抬腿幅度比示范大", "腿抬得不够高"),
    "左膝": ("膝盖弯曲过度", "膝盖没弯到位"),
    "右膝": ("膝盖弯曲过度", "膝盖没弯到位"),
    "躯干扭转": ("转体比示范多", "转体不足"),
    "躯干侧倾": ("身体倾斜比示范多", "身体没有跟着倾"),
}


def _grade(total):
    """按总分返回中文等级。"""
    if total >= 90:
        return "优秀"
    if total >= 75:
        return "良好"
    if total >= 60:
        return "及格"
    return "需努力"


def _joint_score(err_deg):
    """把关节角误差（度）映射为 0~100 的单关节得分。"""
    return np.interp(np.asarray(err_deg), _ERR_TABLE_X, _ERR_TABLE_Y)


def _speed(pose, fps):
    """计算动作速度序列（单位：身体尺度/秒）。"""
    if len(pose) < 2:
        return np.zeros(1)
    d = np.linalg.norm(np.diff(pose, axis=0), axis=(1, 2)) * fps
    return np.concatenate([[0.0], d])


def _amplitude(pose):
    """四肢末端的空间活动幅度（标准差之和），衡量动作舒展度。"""
    pts = pose[:, [3, 6, 13, 16], :]  # 左右脚踝 + 左右手腕
    return float(np.std(pts, axis=0).sum())


def _smoothness(pose, fps):
    """动作平滑度：二阶差分的均值，越大越抖。"""
    if len(pose) < 3:
        return 1.0
    acc = np.linalg.norm(np.diff(pose, n=2, axis=0), axis=(1, 2)) * (fps ** 2)
    return float(np.mean(acc) + 1e-6)


def align_sequences(user_pose, teacher_pose):
    """用 DTW 对齐两条 3D 序列。

    Args:
        user_pose: (T1, 17, 3) 已归一化的学员 3D 坐标。
        teacher_pose: (T2, 17, 3) 已归一化的示范 3D 坐标。

    Returns:
        (distance, path)：路径为 [(user_idx, teacher_idx), ...]。
    """
    u = np.asarray(user_pose).reshape(len(user_pose), -1)
    t = np.asarray(teacher_pose).reshape(len(teacher_pose), -1)
    return dtw_alignment(u, t)


def build_corrections(err_deg, diff_deg, teacher_times, teacher_idx, fps):
    """从连续误差区间生成纠错条目。

    Args:
        err_deg: (L, 10) 对齐后的角度误差绝对值（度）。
        diff_deg: (L, 10) 学员减示范的有符号角度差（度）。
        teacher_times: (T2,) 示范每帧的时间戳（秒）。
        teacher_idx: (L,) 每个对齐步对应的示范帧索引。
        fps: 采样帧率。

    Returns:
        纠错字典列表，按峰值误差从大到小排序。
    """
    names = angle_names()
    err = np.asarray(err_deg)
    diff = np.asarray(diff_deg)
    times = np.asarray(teacher_times)[np.asarray(teacher_idx)]
    win = 5
    if len(err) >= win:
        kernel = np.ones(win) / win
        err_s = np.stack([np.convolve(err[:, k], kernel, mode="same") for k in range(err.shape[1])], axis=1)
    else:
        err_s = err

    min_frames = max(int(ERR_ALERT_SECONDS * fps), 3)
    results = []
    for k, (name, part) in enumerate(names):
        over = err_s[:, k] > ERR_ALERT_DEG
        i = 0
        while i < len(over):
            if not over[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(over) and over[j + 1]:
                j += 1
            if j - i + 1 >= min_frames:
                peak = float(np.max(err[i:j + 1, k]))
                mean_diff = float(np.mean(diff[i:j + 1, k]))
                start = float(times[i])
                end = float(times[j])
                big, small = _ADVICE.get(name, ("与示范差异较大", "与示范差异较大"))
                advice = big if mean_diff > 0 else small
                results.append({
                    "joint": name,
                    "part": part,
                    "start": round(start, 2),
                    "end": round(end, 2),
                    "peak_deg": round(peak, 1),
                    "mean_deg": round(float(np.mean(err[i:j + 1, k])), 1),
                    "direction": "偏大" if mean_diff > 0 else "偏小",
                    "advice": advice,
                })
            i = j + 1

    results.sort(key=lambda r: r["peak_deg"], reverse=True)
    return results


def _correction_text(c):
    """把纠错条目转成一句中文建议。"""
    return (
        f"{c['joint']}在 {c['start']:.1f}-{c['end']:.1f}s 间比示范"
        f"{'多' if c['direction'] == '偏大' else '少'}了约 {c['peak_deg']:.0f}°，{c['advice']}"
    )


def evaluate_3d(user, teacher, engine=None):
    """完整 3D 评估：对齐后输出四维评分、逐关节误差与纠错清单。

    Args:
        user: pose3d.pipeline.analyze_video 的输出。
        teacher: 同上，示范视频的分析结果。
        engine: 引擎信息（写入报告，便于追溯）。

    Returns:
        与旧版报告兼容的 dict，额外包含 corrections / joint_errors / engine。
    """
    u_angles = np.asarray(user["angles"], dtype=np.float64)
    t_angles = np.asarray(teacher["angles"], dtype=np.float64)
    u_pose = np.asarray(user["pose3d"], dtype=np.float64)
    t_pose = np.asarray(teacher["pose3d"], dtype=np.float64)

    if len(u_angles) < 5 or len(t_angles) < 5:
        return {
            "total": 0.0, "grade": "需努力",
            "dims": {"technique": 0.0, "rhythm": 0.0, "art": 0.0, "overall": 0.0},
            "completion": 0.0, "dtw_distance": 0.0,
            "suggestions": ["有效动作帧太少，请确保全身入镜并完整跳一遍"],
            "corrections": [], "joint_errors": {},
            "user_frames": len(u_angles), "teacher_frames": len(t_angles),
            "engine": engine or {},
        }

    dist, path = align_sequences(u_pose, t_pose)
    if not path:
        return {
            "total": 0.0, "grade": "需努力",
            "dims": {"technique": 0.0, "rhythm": 0.0, "art": 0.0, "overall": 0.0},
            "completion": 0.0, "dtw_distance": 0.0,
            "suggestions": ["动作序列无法对齐，请重新完整跳一遍"],
            "corrections": [], "joint_errors": {},
            "user_frames": len(u_angles), "teacher_frames": len(t_angles),
            "engine": engine or {},
        }
    ui = np.array([p[0] for p in path])
    ti = np.array([p[1] for p in path])

    err_deg = np.degrees(np.abs(u_angles[ui] - t_angles[ti]))
    diff_deg = np.degrees(u_angles[ui] - t_angles[ti])

    # 技术分：按部位加权，避免单一关节主导
    names = angle_names()
    per_joint = _joint_score(err_deg).mean(axis=0)
    joint_errors = {
        name: round(float(err_deg[:, k].mean()), 1)
        for k, (name, _) in enumerate(names)
    }
    part_scores = {}
    for part, weight in PART_WEIGHTS.items():
        idx = [k for k, (_, p) in enumerate(names) if p == part]
        part_scores[part] = float(per_joint[idx].mean()) if idx else 0.0
    technique = sum(PART_WEIGHTS[p] * part_scores[p] for p in PART_WEIGHTS)

    # 韵律分：在 DTW 对齐点上比较速度曲线，不再重采样抹掉快慢
    u_speed = _speed(u_pose, user["fps"])
    t_speed = _speed(t_pose, teacher["fps"])
    su, st = u_speed[ui], t_speed[ti]
    if np.std(su) > 1e-8 and np.std(st) > 1e-8:
        corr = float(np.corrcoef(su, st)[0, 1])
    else:
        corr = 0.0
    corr_score = np.clip((corr + 1.0) / 2.0, 0.0, 1.0)
    ratio = float(np.mean(su) / (np.mean(st) + 1e-6))
    tempo_score = float(np.clip(1.0 - abs(np.log(max(ratio, 1e-3))), 0.0, 1.0))
    rhythm = 100.0 * (0.7 * corr_score + 0.3 * tempo_score)

    # 艺术分：幅度比 + 平滑度比
    ua, ta = _amplitude(u_pose), _amplitude(t_pose)
    amp_ratio = min(ua, ta) / max(ua, ta, 1e-6)
    us, ts = _smoothness(u_pose, user["fps"]), _smoothness(t_pose, teacher["fps"])
    smooth_ratio = min(us, ts) / max(us, ts, 1e-6)
    art = 100.0 * np.clip(0.55 * amp_ratio + 0.45 * smooth_ratio, 0.0, 1.0)

    # 完成度：用时长比，避免抽帧差异影响
    completion = float(np.clip(user["duration"] / max(teacher["duration"], 1e-6), 0.0, 1.0))

    total = (
        W_TECHNIQUE * technique
        + W_RHYTHM * rhythm
        + W_ART * art
        + W_COMPLETION * 100.0 * completion
    )

    corrections = build_corrections(err_deg, diff_deg, teacher["times"], ti, user["fps"])

    suggestions = [_correction_text(c) for c in corrections[:3]]
    if rhythm < 65:
        suggestions.append("动作速度与示范差异较大，建议先放慢跟练再逐步回到原速")
    if completion < 0.85:
        suggestions.append(f"只完成了示范的 {completion * 100:.0f}%，建议完整跳完整段动作")
    if not suggestions:
        suggestions.append("动作完成度很好，继续保持")

    return {
        "total": round(float(total), 1),
        "grade": _grade(float(total)),
        "dims": {
            "technique": round(float(technique), 1),
            "rhythm": round(float(rhythm), 1),
            "art": round(float(art), 1),
            "overall": round(100.0 * completion, 1),
        },
        "part_scores": {k: round(v, 1) for k, v in part_scores.items()},
        "completion": round(completion, 3),
        "dtw_distance": round(float(dist), 3),
        "joint_errors": joint_errors,
        "corrections": corrections[:8],
        "suggestions": suggestions,
        "user_frames": int(len(u_angles)),
        "teacher_frames": int(len(t_angles)),
        "engine": engine or {},
        "timing": {
            "user": user.get("timing", {}),
            "teacher": teacher.get("timing", {}),
        },
    }


def _segment_levels(err_row):
    """把一帧的 10 个关节角误差换算成 9 段骨骼的到位等级。

    Args:
        err_row: (10,) 该帧各关节角误差（度）。

    Returns:
        [左上臂, 左前臂, 右上臂, 右前臂, 左大腿, 左小腿, 右大腿, 右小腿, 躯干]
        的等级列表：0 到位 / 1 有偏差 / 2 明显偏离。
    """
    seg_err = [err_row[k] for k in _OVERLAY_SEG_COLS]
    seg_err.append(max(err_row[8], err_row[9]))  # 躯干扭转/侧倾取较大值
    return [
        0 if e < OVERLAY_OK_DEG else (1 if e < OVERLAY_WARN_DEG else 2)
        for e in seg_err
    ]


def _map_ghost(teacher_kp, teacher_aspect, student_kp, student_aspect):
    """把示范 2D 骨架映射到学员画面坐标系。

    以双髋中点为锚点、以躯干长度等比缩放，使示范骨架正好落在学员身上，
    便于直接看出哪个部位偏离。

    Args:
        teacher_kp: (17,2) 示范关键点（自身画面归一化坐标）。
        teacher_aspect: 示范画面宽高比。
        student_kp: (17,2) 学员关键点（自身画面归一化坐标）。
        student_aspect: 学员画面宽高比。

    Returns:
        (17,2) 映射到学员画面后的示范骨架，无法计算尺度时返回 None。
    """
    t = np.asarray(teacher_kp, dtype=np.float64).copy()
    s = np.asarray(student_kp, dtype=np.float64).copy()
    t[:, 0] *= teacher_aspect
    s[:, 0] *= student_aspect
    t_len = float(np.linalg.norm(t[THORAX] - t[ROOT]))
    s_len = float(np.linalg.norm(s[THORAX] - s[ROOT]))
    if t_len < 1e-6 or s_len < 1e-6:
        return None
    ghost = (t - t[ROOT]) * (s_len / t_len) + s[ROOT]
    ghost[:, 0] /= student_aspect
    return ghost


def build_overlay(user, teacher):
    """生成逐帧骨架叠加数据（学员骨架 + 示范 ghost + 分段等级）。

    单独落盘，避免把上百 KB 的逐帧坐标塞进报告 JSON。

    Args:
        user: pose3d.pipeline.analyze_video 的学员结果。
        teacher: pose3d.pipeline.analyze_video 的示范结果。

    Returns:
        dict 或 None：{"fps", "frames": [{t, kp, ghost, levels}, ...],
        "align": [{teacher_t, student_t}, ...]}。
        align 把示范时间映射到 DTW 对齐后的学员时间，供报告页同步回放。
        缺少 2D 关键点或有效帧不足时返回 None。
    """
    if "kp2d" not in user or "kp2d" not in teacher:
        return None
    u_angles = np.asarray(user["angles"], dtype=np.float64)
    t_angles = np.asarray(teacher["angles"], dtype=np.float64)
    if len(u_angles) < 5 or len(t_angles) < 5:
        return None

    _, path = align_sequences(user["pose3d"], teacher["pose3d"])
    if not path:
        return None
    ui = np.array([p[0] for p in path])
    ti = np.array([p[1] for p in path])
    err_deg = np.degrees(np.abs(u_angles[ui] - t_angles[ti]))

    u_kp = np.asarray(user["kp2d"], dtype=np.float64)
    t_kp = np.asarray(teacher["kp2d"], dtype=np.float64)
    u_aspect = float(user.get("aspect") or 4 / 3)
    t_aspect = float(teacher.get("aspect") or 4 / 3)

    frames = []
    seen = set()
    for step, idx in enumerate(ui):
        i = int(idx)
        if i in seen:  # 同一学员帧对齐多次时只保留首次
            continue
        seen.add(i)
        frame = {
            "t": round(float(user["times"][i]), 3),
            "kp": np.round(u_kp[i], 4).tolist(),
            "levels": _segment_levels(err_deg[step]),
        }
        ghost = _map_ghost(t_kp[int(ti[step])], t_aspect, u_kp[i], u_aspect)
        if ghost is not None:
            frame["ghost"] = np.round(ghost, 4).tolist()
        frames.append(frame)

    align = []
    seen_teacher = set()
    for step, t_idx in enumerate(ti):
        j = int(t_idx)
        if j in seen_teacher:
            continue
        seen_teacher.add(j)
        align.append({
            "teacher_t": round(float(teacher["times"][j]), 3),
            "student_t": round(float(user["times"][int(ui[step])]), 3),
        })

    return {"fps": float(user.get("fps") or 0.0), "frames": frames, "align": align}
