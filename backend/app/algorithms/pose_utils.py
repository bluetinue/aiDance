"""人体姿态关键点工具：归一化、肢体向量、关节角度计算。

关键点格式遵循 MediaPipe Pose 的 33 点定义：
输入为 (33, 4) 数组，每行 [x, y, z, visibility]（图像归一化坐标）。
"""
import numpy as np

# MediaPipe 33 个关键点中本系统用到的核心索引
NOSE = 0
LEFT_SHOULDER, RIGHT_SHOULDER = 11, 12
LEFT_ELBOW, RIGHT_ELBOW = 13, 14
LEFT_WRIST, RIGHT_WRIST = 15, 16
LEFT_HIP, RIGHT_HIP = 23, 24
LEFT_KNEE, RIGHT_KNEE = 25, 26
LEFT_ANKLE, RIGHT_ANKLE = 27, 28

# 肢体定义：(近端索引, 远端索引, 中文名)，方向统一为 近端 -> 远端
LIMBS = [
    (LEFT_SHOULDER, LEFT_ELBOW, "左上臂"),
    (LEFT_ELBOW, LEFT_WRIST, "左前臂"),
    (RIGHT_SHOULDER, RIGHT_ELBOW, "右上臂"),
    (RIGHT_ELBOW, RIGHT_WRIST, "右前臂"),
    (LEFT_HIP, LEFT_KNEE, "左大腿"),
    (LEFT_KNEE, LEFT_ANKLE, "左小腿"),
    (RIGHT_HIP, RIGHT_KNEE, "右大腿"),
    (RIGHT_KNEE, RIGHT_ANKLE, "右小腿"),
]

# 关节角定义：(A, B, C, 名称)，角度为 ∠ABC，顶点为 B
JOINTS = [
    (LEFT_SHOULDER, LEFT_ELBOW, LEFT_WRIST, "左肘"),
    (RIGHT_SHOULDER, RIGHT_ELBOW, RIGHT_WRIST, "右肘"),
    (LEFT_HIP, LEFT_KNEE, LEFT_ANKLE, "左膝"),
    (RIGHT_HIP, RIGHT_KNEE, RIGHT_ANKLE, "右膝"),
    (LEFT_HIP, LEFT_SHOULDER, LEFT_ELBOW, "左肩"),
    (RIGHT_HIP, RIGHT_SHOULDER, RIGHT_ELBOW, "右肩"),
    (LEFT_SHOULDER, LEFT_HIP, LEFT_KNEE, "左髋"),
    (RIGHT_SHOULDER, RIGHT_HIP, RIGHT_KNEE, "右髋"),
]


# 左右镜像时 MediaPipe 33 点的索引对换表
_MIRROR_PAIRS = [(1, 4), (2, 5), (3, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 16), (17, 18),
                 (19, 20), (21, 22), (23, 24), (25, 26), (27, 28), (29, 30), (31, 32)]
MIRROR_INDEX = np.arange(33)
for _a, _b in _MIRROR_PAIRS:
    MIRROR_INDEX[_a], MIRROR_INDEX[_b] = _b, _a


def mirror_landmarks(lm: np.ndarray) -> np.ndarray:
    """
    水平镜像关键点：x 取 1-x，并对换左右关键点。

    Args:
        lm: (33, 4) 图像归一化坐标关键点

    Returns:
        镜像后的 (33, 4) 数组（新对象）
    """
    out = np.asarray(lm, dtype=np.float64)[MIRROR_INDEX].copy()
    out[:, 0] = 1.0 - out[:, 0]
    return out


def landmarks_to_array(landmarks):
    """将前端上传的关键点列表转为 (33, 4) numpy 数组。

    Args:
        landmarks: 长度 >= 33 的列表，每项 [x, y, z] 或 [x, y, z, visibility]。

    Returns:
        (33, 4) 数组；visibility 缺失时补 1.0。

    Raises:
        ValueError: 关键点数量不足 33 时抛出。
    """
    arr = np.asarray(landmarks, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] < 33:
        raise ValueError(f"关键点数量不足: {arr.shape}")
    arr = arr[:33]
    if arr.shape[1] == 3:
        arr = np.concatenate([arr, np.ones((33, 1))], axis=1)
    return arr[:, :4]


def normalize_pose(lm, aspect=None):
    """归一化姿态：以双髋中心为原点、肩髋距离为尺度，消除身高与站位远近差异。

    Args:
        lm: (33, 4) 原始关键点数组。
        aspect: 画面宽高比 width/height。MediaPipe 的 x 按宽度归一化、y 按高度归一化，
            给定该值后把 x、z 换算到与 y 同一尺度，避免横竖屏画幅不同造成肢体方向形变。

    Returns:
        (33, 3) 归一化后的三维坐标。
    """
    pts = lm[:, :3]
    if aspect and aspect > 0:
        pts = pts.copy()
        pts[:, 0] *= aspect
        pts[:, 2] *= aspect
    mid_hip = (pts[LEFT_HIP] + pts[RIGHT_HIP]) / 2.0
    mid_shoulder = (pts[LEFT_SHOULDER] + pts[RIGHT_SHOULDER]) / 2.0
    scale = float(np.linalg.norm(mid_shoulder - mid_hip))
    if scale < 1e-6:
        scale = 1.0
    return (pts - mid_hip) / scale


def limb_vectors(norm):
    """计算 8 个单位化肢体向量。

    Args:
        norm: (33, 3) 归一化姿态。

    Returns:
        (8, 3) 单位向量数组，对应 LIMBS 顺序。
    """
    vecs = []
    for a, b, _ in LIMBS:
        v = norm[b] - norm[a]
        n = float(np.linalg.norm(v))
        vecs.append(v / n if n > 1e-6 else np.zeros(3))
    return np.asarray(vecs)


def joint_angles(norm):
    """计算 8 个关节角。

    Args:
        norm: (33, 3) 归一化姿态。

    Returns:
        (8,) 弧度数组，对应 JOINTS 顺序。
    """
    angles = []
    for a, b, c, _ in JOINTS:
        ba = norm[a] - norm[b]
        bc = norm[c] - norm[b]
        cos = float(np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc) + 1e-9))
        angles.append(float(np.arccos(np.clip(cos, -1.0, 1.0))))
    return np.asarray(angles)


def mean_visibility(lm):
    """计算关键点平均可见度，用于判断人体是否完整入镜。

    Args:
        lm: (33, 4) 原始关键点数组。

    Returns:
        0~1 的平均可见度。
    """
    return float(np.mean(lm[:, 3]))


def movement_energy(norm_seq):
    """计算动作能量序列（相邻帧关键点位移总和），用于韵律分析。

    Args:
        norm_seq: (T, 33, 3) 归一化姿态序列。

    Returns:
        (T-1,) 每帧的动作能量。
    """
    if len(norm_seq) < 2:
        return np.zeros(1)
    diff = np.diff(norm_seq, axis=0)
    return np.linalg.norm(diff, axis=(1, 2))
