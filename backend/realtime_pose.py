"""服务端 2D 姿态提取：给微信小程序用。

小程序没有 DOM / Canvas 之外的能力，无法运行 MediaPipe 的 JS 版本，
所以由小程序把摄像头画面抽成一帧 JPEG 传上来，这里用后端已安装的
rtmlib（RTMPose）提取 COCO-17 关键点，再映射成本系统统一的
MediaPipe 33 点格式，评分逻辑与浏览器端完全一致。
"""
import os
import threading
import time

import cv2
import numpy as np

from pose3d.models import Pose2DEngine

# COCO-17 → MediaPipe-33 索引映射。
# 只映射评分与画骨架真正会用到的点，其余点保持 visibility=0，
# 前端绘制时会把这类点对应的连线跳过。
COCO_TO_MP = {
    0: 0,      # 鼻子
    5: 11,     # 左肩
    6: 12,     # 右肩
    7: 13,     # 左肘
    8: 14,     # 右肘
    9: 15,     # 左腕
    10: 16,    # 右腕
    11: 23,    # 左髋
    12: 24,    # 右髋
    13: 25,    # 左膝
    14: 26,    # 右膝
    15: 27,    # 左踝
    16: 28,    # 右踝
}

_ENGINE = None
_LOCK = threading.Lock()
_VIDEO_LOCK = threading.RLock()


def _engine():
    """惰性创建全局 RTMPose 引擎。

    默认 performance（YOLOX-x + RTMPose-x 288×384），精度最高；
    检测器按 det_every 节流，实时链路不会每帧都跑 640×640 检测。
    若设备太慢，可用 DANCE_RT_MODE=balanced / lightweight 降档。

    Returns:
        Pose2DEngine 实例（首次调用会加载 ONNX 权重）。
    """
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    with _LOCK:
        if _ENGINE is None:
            mode = os.environ.get("DANCE_RT_MODE", "performance")
            engine = Pose2DEngine(mode=mode)
            engine.load()
            _ENGINE = engine
    return _ENGINE


def begin_video():
    """离线视频分析开始：串行化并重置检测流状态。

    视频逐帧分析要复用上一帧的人体框（否则 performance 模式每帧都检测会慢 10 倍），
    但多个请求并发会互相覆盖框状态，所以这里用锁串行化。
    """
    _VIDEO_LOCK.acquire()
    _engine().reset_stream()


def end_video():
    """离线视频分析结束：释放串行锁。"""
    try:
        _VIDEO_LOCK.release()
    except RuntimeError:
        pass


def decode_image(data):
    """把上传的图片字节解码为 OpenCV 图像。

    Args:
        data: JPEG / PNG 文件字节。

    Returns:
        (BGR 图像, 宽高比)；解码失败返回 (None, 0.0)。
    """
    buf = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        return None, 0.0
    h, w = img.shape[:2]
    return img, (w / h if h else 0.0)


def detect_landmarks(img, stream=False):
    """从一张 BGR 图像中提取 MediaPipe 33 点关键点。

    Args:
        img: OpenCV BGR 图像。
        stream: 是否按流式处理（跨调用复用上一帧的人体框，检测器按 det_every 节流）。
            实时逐帧上传用 True；单独识图用 False。

    Returns:
        (33, 4) 数组，每行 [x, y, z, visibility]，x/y 按宽高归一化；
        画面中没有可信人体时返回 None。
    """
    h, w = img.shape[:2]
    engine = _engine()
    if stream:
        # 与离线视频共用同一套检测框；RLock 允许 begin_video 持锁期间重入
        with _VIDEO_LOCK:
            kp, conf = engine.extract_stream(img)
    else:
        kps, confs = engine.extract([img])
        if kps is None or len(kps) == 0 or confs is None:
            return None
        kp, conf = kps[0], confs[0]
    if kp is None or conf is None:
        return None
    if float(np.mean(conf)) <= 0.05:
        return None

    out = np.zeros((33, 4), dtype=np.float64)
    for coco_idx, mp_idx in COCO_TO_MP.items():
        x, y = kp[coco_idx]
        out[mp_idx] = [float(x) / w, float(y) / h, 0.0, float(conf[coco_idx])]
    return out


def _alpha(dt, cutoff):
    """由截止频率与时间步长计算低通系数（支持数组 cutoff）。"""
    tau = 1.0 / (2.0 * np.pi * np.maximum(cutoff, 1e-6))
    return 1.0 / (1.0 + tau / max(dt, 1e-6))


class LandmarkSmoother:
    """流式 One-Euro 关键点平滑器：压抖动，但不拖慢快速动作。

    小程序逐帧上传，服务端每帧独立出点、帧间无约束，骨架会「跳」，
    角度抖动直接导致分数乱跳。这里维护上一帧状态做速度自适应低通：
    静止时强平滑，快速挥臂时自动放行，兼顾稳定与跟手。

    每个练习会话一个实例，避免不同用户的状态串到一起。
    """

    def __init__(self, min_cutoff=1.0, beta=0.015, d_cutoff=1.0):
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self._t = None
        self._x = None
        self._dx = None

    def reset(self):
        """清空历史状态（重新开始练习时调用）。"""
        self._t = None
        self._x = None
        self._dx = None

    def update(self, lm, now=None):
        """输入一帧 (33,4) 原始关键点，返回 x/y 已平滑的副本。

        Args:
            lm: detect_landmarks 返回的 (33,4) 数组。
            now: 时间戳（秒）；缺省取当前时间，用于计算真实帧间隔。

        Returns:
            (33,4) 新数组，visibility 与 z 保持原值。
        """
        now = time.time() if now is None else float(now)
        vis = np.asarray(lm[:, 3], dtype=np.float64)
        xy = np.asarray(lm[:, :2], dtype=np.float64)
        out = np.array(lm, dtype=np.float64, copy=True)
        # 只平滑真实存在的点（RTMPose 未映射点 vis=0，保持 -1 占位）
        valid = (vis > 0)[:, None]

        if self._x is None or self._t is None:
            self._t = now
            self._x = xy.copy()
            self._dx = np.zeros_like(xy)
            return out

        dt = float(np.clip(now - self._t, 1e-3, 0.5))
        self._t = now
        v = (xy - self._x) / dt
        a_d = _alpha(dt, self.d_cutoff)
        self._dx = a_d * v + (1.0 - a_d) * self._dx
        cutoff = self.min_cutoff + self.beta * np.abs(self._dx)
        a = _alpha(dt, cutoff)
        smoothed = a * xy + (1.0 - a) * self._x
        self._x = np.where(valid, smoothed, self._x)

        out[:, 0] = np.where(valid[:, 0], self._x[:, 0], xy[:, 0])
        out[:, 1] = np.where(valid[:, 0], self._x[:, 1], xy[:, 1])
        return out


def to_template_landmarks(lm):
    """把 detect_landmarks 的 33 点转成示范模板格式。

    RTMPose 没有耳、眼、脚尖等点，如果按 0 保存会被前端画到画面左上角，
    所以统一写成 -1，前端绘制 ghost 时据此跳过这些连线。

    Args:
        lm: detect_landmarks 返回的 (33, 4) 数组。

    Returns:
        [[x, y, z, visibility] x 33]，未映射点为 [-1, -1, -1, 0]。
    """
    out = []
    for p in lm:
        if float(p[3]) <= 0:
            out.append([-1.0, -1.0, -1.0, 0.0])
        else:
            out.append([
                round(float(p[0]), 4),
                round(float(p[1]), 4),
                0.0,
                round(float(p[3]), 3),
            ])
    return out


def iter_video_frames(path, target_fps=10.0):
    """按目标帧率遍历视频帧。

    手机上传的视频常见 25/30fps，逐帧推理会白白多花两三倍时间，
    这里按固定间隔抽帧，保证动作细节够用的同时把耗时压在可接受范围。

    Args:
        path: 本地视频文件路径。
        target_fps: 抽帧后的目标帧率。

    Yields:
        (秒数, BGR 图像)。
    """
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(int(round(fps / target_fps)), 1)
    idx = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if idx % step == 0:
                yield idx / fps, frame
            idx += 1
    finally:
        cap.release()
