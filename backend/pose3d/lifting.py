"""2D → 3D 提升：COCO-17 映射到 H36M-17，再用 MotionBERT 推理。

MotionBERT 的 ONNX 输入/输出均为 (1, T, 17, 3)：
- 输入：归一化到 [-1, 1] 的 2D 坐标，第三通道为置信度；
- 输出：以骨盆为原点的 3D 关节位置（相对坐标）。
"""
import numpy as np

# COCO-17 关键点索引
COCO_NOSE = 0
COCO_L_EAR, COCO_R_EAR = 3, 4
COCO_L_SHOULDER, COCO_R_SHOULDER = 5, 6
COCO_L_ELBOW, COCO_R_ELBOW = 7, 8
COCO_L_WRIST, COCO_R_WRIST = 9, 10
COCO_L_HIP, COCO_R_HIP = 11, 12
COCO_L_KNEE, COCO_R_KNEE = 13, 14
COCO_L_ANKLE, COCO_R_ANKLE = 15, 16

# MotionBERT 的时间窗口
DEFAULT_WINDOW = 243
DEFAULT_STRIDE = 81


def coco_to_h36m(kp2d, conf):
    """把 COCO-17 关键点重排为 H36M-17 布局。

    H36M 中的骨盆、脊柱、胸腔、头部在 COCO 里没有直接对应点，
    用双侧髋/肩/耳的中点推导，这是 VideoPose3D 系列的通用做法。

    Args:
        kp2d: (T, 17, 2) COCO 坐标。
        conf: (T, 17) 置信度。

    Returns:
        (T, 17, 3)：H36M 布局，第三维为置信度。
    """
    kp = np.asarray(kp2d, dtype=np.float32)
    cf = np.asarray(conf, dtype=np.float32)
    t = len(kp)
    out = np.zeros((t, 17, 3), dtype=np.float32)

    root = (kp[:, COCO_L_HIP] + kp[:, COCO_R_HIP]) / 2.0
    thorax = (kp[:, COCO_L_SHOULDER] + kp[:, COCO_R_SHOULDER]) / 2.0
    ears = (kp[:, COCO_L_EAR] + kp[:, COCO_R_EAR]) / 2.0

    c_root = np.minimum(cf[:, COCO_L_HIP], cf[:, COCO_R_HIP])
    c_thorax = np.minimum(cf[:, COCO_L_SHOULDER], cf[:, COCO_R_SHOULDER])
    c_ears = np.minimum(cf[:, COCO_L_EAR], cf[:, COCO_R_EAR])

    mapping = {
        0: (root, c_root),
        1: (kp[:, COCO_R_HIP], cf[:, COCO_R_HIP]),
        2: (kp[:, COCO_R_KNEE], cf[:, COCO_R_KNEE]),
        3: (kp[:, COCO_R_ANKLE], cf[:, COCO_R_ANKLE]),
        4: (kp[:, COCO_L_HIP], cf[:, COCO_L_HIP]),
        5: (kp[:, COCO_L_KNEE], cf[:, COCO_L_KNEE]),
        6: (kp[:, COCO_L_ANKLE], cf[:, COCO_L_ANKLE]),
        7: ((root + thorax) / 2.0, np.minimum(c_root, c_thorax)),
        8: (thorax, c_thorax),
        9: (kp[:, COCO_NOSE], cf[:, COCO_NOSE]),
        10: ((kp[:, COCO_NOSE] + ears) / 2.0, np.minimum(cf[:, COCO_NOSE], c_ears)),
        11: (kp[:, COCO_L_SHOULDER], cf[:, COCO_L_SHOULDER]),
        12: (kp[:, COCO_L_ELBOW], cf[:, COCO_L_ELBOW]),
        13: (kp[:, COCO_L_WRIST], cf[:, COCO_L_WRIST]),
        14: (kp[:, COCO_R_SHOULDER], cf[:, COCO_R_SHOULDER]),
        15: (kp[:, COCO_R_ELBOW], cf[:, COCO_R_ELBOW]),
        16: (kp[:, COCO_R_WRIST], cf[:, COCO_R_WRIST]),
    }
    for idx, (xy, c) in mapping.items():
        out[:, idx, :2] = xy
        out[:, idx, 2] = c
    return out


def normalize_screen(kp3ch, width, height):
    """把像素坐标等比归一化到 [-1, 1]，保持人体比例。

    以画面长边为统一缩放基准：宽屏视频的 y 分量会落在 [-h/w, h/w]，
    竖屏视频的 x 分量会落在 [-w/h, w/h]。这样 4:3 与 9:16 之间互换
    不会拉伸骨架，关节角不受画幅宽高比影响。

    Args:
        kp3ch: (T, 17, 3) 像素坐标 + 置信度。
        width: 视频宽度。
        height: 视频高度。

    Returns:
        (T, 17, 3) 归一化后的输入。
    """
    out = np.asarray(kp3ch, dtype=np.float32).copy()
    side = float(max(width, height, 1))
    out[..., 0] = (out[..., 0] - width / 2.0) * 2.0 / side
    out[..., 1] = (out[..., 1] - height / 2.0) * 2.0 / side
    return out


def normalize_body_scale(seq, target=0.25):
    """以躯干长度统一骨架尺度，消除取景远近、分辨率与画幅比例带来的差异。

    MotionBERT 对输入骨架的绝对尺寸敏感：同一个人物在同一段视频里，
    缩小 25% 输入就会让关节角平均漂移约 9°。这里把每段序列的
    「双髋中点 → 双肩中点」长度归一到固定值，使不同机位/画幅可比。

    Args:
        seq: (T, 17, 3) 已做屏幕归一化的 2D 序列。
        target: 归一化后的目标躯干长度。

    Returns:
        (T, 17, 3) 以髋中心为锚点、按比例缩放后的序列。
    """
    arr = np.asarray(seq, dtype=np.float32).copy()
    # H36M-17：0 骨盆，1/4 右/左髋，8 胸腔，11/14 左/右肩
    root = (arr[:, 1, :2] + arr[:, 4, :2]) / 2.0
    thorax = (arr[:, 11, :2] + arr[:, 14, :2]) / 2.0
    torso = np.linalg.norm(thorax - root, axis=1)
    valid = torso[torso > 1e-4]
    if len(valid) == 0:
        return arr
    scale = target / float(np.median(valid))
    arr[:, :, :2] = (arr[:, :, :2] - root[:, None, :]) * scale + root[:, None, :]
    return arr


def run_lifting(session, seq, window=DEFAULT_WINDOW, stride=DEFAULT_STRIDE):
    """对完整序列做滑窗 3D 提升，重叠区域加权平均。

    Args:
        session: onnxruntime 会话。
        seq: (T, 17, 3) 归一化后的 2D 序列。
        window: 时间窗口长度（MotionBERT 固定 243）。
        stride: 滑窗步长。

    Returns:
        (T, 17, 3) 3D 关节坐标（根节点相对）。
    """
    arr = np.asarray(seq, dtype=np.float32)
    total = len(arr)
    input_name = session.get_inputs()[0].name

    if total <= window:
        pad = window - total
        padded = np.concatenate([arr, np.repeat(arr[-1:], pad, axis=0)], axis=0)
        out = session.run(None, {input_name: padded[None]})[0][0]
        return out[:total].astype(np.float64)

    acc = np.zeros((total, 17, 3), dtype=np.float64)
    weight = np.zeros(total, dtype=np.float64)
    taper = np.hanning(window) + 0.05

    starts = list(range(0, total - window + 1, stride))
    if starts[-1] != total - window:
        starts.append(total - window)

    for start in starts:
        seg = arr[start:start + window][None]
        pred = np.asarray(session.run(None, {input_name: seg})[0][0], dtype=np.float64)
        acc[start:start + window] += pred * taper[:, None, None]
        weight[start:start + window] += taper

    return acc / np.maximum(weight[:, None, None], 1e-6)
