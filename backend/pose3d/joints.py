"""H36M-17 布局的 3D 解剖关节角计算。

与旧的 2D 方案不同：这里的角度在三维空间中计算，能区分"抬手"和"手臂前伸"，
也是"动作纠错要准"的前提。
"""
import numpy as np

# H36M-17 关节索引
ROOT = 0
R_HIP, R_KNEE, R_ANKLE = 1, 2, 3
L_HIP, L_KNEE, L_ANKLE = 4, 5, 6
SPINE = 7
THORAX = 8
NECK = 9
HEAD = 10
L_SHOULDER, L_ELBOW, L_WRIST = 11, 12, 13
R_SHOULDER, R_ELBOW, R_WRIST = 14, 15, 16

# 三关节夹角定义：(A, B, C, 名称, 部位)，顶点为 B
ANGLE_DEFS = [
    (L_SHOULDER, L_ELBOW, L_WRIST, "左肘", "手臂"),
    (R_SHOULDER, R_ELBOW, R_WRIST, "右肘", "手臂"),
    (THORAX, L_SHOULDER, L_ELBOW, "左肩", "手臂"),
    (THORAX, R_SHOULDER, R_ELBOW, "右肩", "手臂"),
    (ROOT, L_HIP, L_KNEE, "左髋", "腿部"),
    (ROOT, R_HIP, R_KNEE, "右髋", "腿部"),
    (L_HIP, L_KNEE, L_ANKLE, "左膝", "腿部"),
    (R_HIP, R_KNEE, R_ANKLE, "右膝", "腿部"),
]

# 部位在技术分中的权重
PART_WEIGHTS = {"手臂": 0.45, "腿部": 0.35, "躯干": 0.20}


def _angle(a, b, c):
    """计算 ∠ABC（弧度），a/b/c 为 (..., 3) 坐标。"""
    ba = a - b
    bc = c - b
    denom = np.linalg.norm(ba, axis=-1) * np.linalg.norm(bc, axis=-1) + 1e-9
    cos = np.sum(ba * bc, axis=-1) / denom
    return np.arccos(np.clip(cos, -1.0, 1.0))


def compute_angles(pose3d):
    """计算逐帧关节角与躯干姿态角。

    Args:
        pose3d: (T, 17, 3) 根节点相对的 3D 关键点。

    Returns:
        (T, 10) 弧度数组，前 8 列对应 ANGLE_DEFS，后 2 列为躯干扭转与躯干侧倾。
    """
    pose = np.asarray(pose3d, dtype=np.float64)
    cols = [_angle(pose[:, a], pose[:, b], pose[:, c]) for a, b, c, _, _ in ANGLE_DEFS]

    # 躯干扭转：肩线在水平面（x-z）上的方向 vs 髋线方向，0 表示正对镜头
    sh = pose[:, R_SHOULDER] - pose[:, L_SHOULDER]
    hp = pose[:, R_HIP] - pose[:, L_HIP]
    sh_xz = np.stack([sh[:, 0], sh[:, 2]], axis=-1)
    hp_xz = np.stack([hp[:, 0], hp[:, 2]], axis=-1)
    cos_tw = np.sum(sh_xz * hp_xz, axis=-1) / (
        np.linalg.norm(sh_xz, axis=-1) * np.linalg.norm(hp_xz, axis=-1) + 1e-9
    )
    twist = np.arccos(np.clip(cos_tw, -1.0, 1.0))

    # 躯干侧倾：骨盆→胸腔向量与竖直轴的夹角。
    # MotionBERT / H36M 相机坐标 Y 轴向下，站立时胸腔 Y 小于骨盆，竖直向上取 -Y。
    torso = pose[:, THORAX] - pose[:, ROOT]
    up = np.zeros_like(torso)
    up[:, 1] = -1.0
    cos_lean = np.sum(torso * up, axis=-1) / (
        np.linalg.norm(torso, axis=-1) + 1e-9
    )
    lean = np.arccos(np.clip(cos_lean, -1.0, 1.0))

    cols.extend([twist, lean])
    return np.stack(cols, axis=-1)


def angle_names():
    """返回 10 个角度的名称与所属部位，顺序与 compute_angles 一致。"""
    names = [(n, p) for _, _, _, n, p in ANGLE_DEFS]
    names.append(("躯干扭转", "躯干"))
    names.append(("躯干侧倾", "躯干"))
    return names


def normalize_scale(pose3d):
    """按骨骼尺度归一化：以髋宽中位数为尺度，消除身高与拍摄距离差异。

    Args:
        pose3d: (T, 17, 3)。

    Returns:
        (T, 17, 3)：骨盆居中、髋宽归一化后的坐标。
    """
    pose = np.asarray(pose3d, dtype=np.float64).copy()
    pose -= pose[:, ROOT:ROOT + 1]
    hip_w = np.linalg.norm(pose[:, R_HIP] - pose[:, L_HIP], axis=-1)
    scale = float(np.median(hip_w)) if len(hip_w) else 1.0
    if not np.isfinite(scale) or scale < 1e-6:
        scale = 1.0
    return pose / scale
