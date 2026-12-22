"""模型管理：RTMPose-x（2D）+ MotionBERT（3D 提升）。

模型均为懒加载，第一次调用时才初始化，避免拖慢 FastAPI 启动。
在 Mac 上用 CPU/CoreML，在 Linux 服务器上会自动切到 CUDA。
"""
import os
import threading
import time

import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.join(BASE_DIR, "models")
MOTIONBERT_PATH = os.path.join(MODEL_DIR, "motionbert_3d_243.onnx")

_lock = threading.Lock()


def _device():
    """选择推理设备：优先 CUDA，其次 MPS 无关（onnxruntime 用 CPU/CoreML）。"""
    env = os.environ.get("DANCE_DEVICE", "").strip().lower()
    if env:
        return env
    return "cpu"


def _providers():
    """选择 onnxruntime 执行后端。

    Mac 上 CoreML 对部分算子支持不全，失败会自动回退到 CPU，
    所以先尝试 CoreML，再回到 CPU。
    """
    import onnxruntime as ort

    available = ort.get_available_providers()
    if os.environ.get("DANCE_USE_COREML", "1") == "1" and "CoreMLExecutionProvider" in available:
        return ["CoreMLExecutionProvider", "CPUExecutionProvider"]
    if "CUDAExecutionProvider" in available and _device() == "cuda":
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


class Pose2DEngine:
    """RTMPose-x 2D 关键点提取，带检测缓存。

    固定机位场景下人体位置变化很小，每 det_every 帧做一次检测、
    其余帧复用上次的框，可以把单帧耗时从约 240ms 降到几十毫秒。
    """

    def __init__(self, mode="performance", det_every=15, det_max_age=1.5):
        self.mode = mode
        self.det_every = max(1, det_every)
        # 检测框最长复用时间（秒）：实时链路只有 2~4fps，只按帧数节流会让框过期好几秒
        self.det_max_age = float(det_max_age)
        self._det = None
        self._pose = None
        self._bbox = None
        self._stream_i = 0
        self._last_det_t = 0.0
        self._stream_lock = threading.Lock()
        self.loaded = False

    def load(self):
        """初始化检测器与姿态模型（会自动下载 ONNX 权重）。"""
        if self.loaded:
            return
        with _lock:
            if self.loaded:
                return
            from rtmlib import Body, YOLOX, RTMPose

            cfg = Body.MODE[self.mode]
            self._det = YOLOX(
                cfg["det"], model_input_size=tuple(cfg["det_input_size"]),
                backend="onnxruntime", device=_device(),
            )
            self._pose = RTMPose(
                cfg["pose"], model_input_size=tuple(cfg["pose_input_size"]),
                backend="onnxruntime", device=_device(),
            )
            self.loaded = True

    def _detect(self, frame):
        """检测画面中最大的人体框，失败时返回 None。"""
        out = self._det(frame)
        if isinstance(out, (tuple, list)):
            boxes, scores = out[0], out[1]
        else:
            boxes, scores = out, None
        if boxes is None or len(boxes) == 0:
            return None
        areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        best = int(np.argmax(areas))
        if scores is not None and float(scores[best]) < 0.3:
            return None
        return boxes[best]

    def extract(self, frames):
        """逐帧提取 2D 关键点。

        Args:
            frames: BGR 图像列表。

        Returns:
            (kp (T,17,2), conf (T,17))。
        """
        self.load()
        h, w = frames[0].shape[:2]
        kps, confs = [], []
        for i, frame in enumerate(frames):
            if i % self.det_every == 0 or self._bbox is None:
                box = self._detect(frame)
                if box is not None:
                    self._bbox = box
            box = self._bbox if self._bbox is not None else [0, 0, w, h]
            kp, score = self._pose(frame, bboxes=[list(box)])
            kps.append(kp[0])
            confs.append(score[0])
            if i % 50 == 0:
                self._bbox = None  # 定期重新检测，防止人体走出旧框
        return np.asarray(kps), np.asarray(confs)

    def reset_stream(self):
        """重置流式状态：换视频/换会话时调用，避免复用上一个人的检测框。"""
        with self._stream_lock:
            self._stream_i = 0
            self._bbox = None
            self._last_det_t = 0.0

    def extract_stream(self, frame):
        """实时流式单帧提取：跨调用累计帧号，按 det_every 节流检测器。

        extract() 每帧都是新批次的第 0 帧，会每帧都跑检测；
        实时场景（小程序逐帧上传）必须跨调用记住帧号，否则 performance 模式
        的 YOLOX-x 检测（640×640）会成为主要耗时。

        Args:
            frame: BGR 图像。

        Returns:
            (kp (17,2), conf (17,))。
        """
        self.load()
        h, w = frame.shape[:2]
        with self._stream_lock:
            now = time.time()
            self._stream_i += 1
            # 两种触发：累计帧数到阈值，或旧框已经用了超过 det_max_age 秒
            need_det = (
                self._bbox is None
                or self._stream_i % self.det_every == 1
                or (now - self._last_det_t) > self.det_max_age
            )
            if need_det:
                box = self._detect(frame)
                self._last_det_t = now
                if box is not None:
                    self._bbox = box
            box = self._bbox if self._bbox is not None else [0, 0, w, h]
            kp, score = self._pose(frame, bboxes=[list(box)])
        return np.asarray(kp[0]), np.asarray(score[0])


class MotionBertLifter:
    """MotionBERT 3D 提升（ONNX Runtime）。"""

    def __init__(self, model_path=MOTIONBERT_PATH):
        self.model_path = model_path
        self._session = None
        self.loaded = False

    def load(self):
        """加载 ONNX 模型。"""
        if self.loaded:
            return
        with _lock:
            if self.loaded:
                return
            if not os.path.exists(self.model_path):
                raise FileNotFoundError(
                    f"未找到 MotionBERT 权重：{self.model_path}，"
                    "请先运行 python scripts/fetch_models.py"
                )
            import onnxruntime as ort

            self._session = ort.InferenceSession(
                self.model_path, providers=_providers()
            )
            self.loaded = True

    def infer(self, seq, window=243, stride=81):
        """对 2D 序列做 3D 提升。

        Args:
            seq: (T, 17, 3) 归一化 2D 序列。
            window: 时间窗口。
            stride: 滑窗步长。

        Returns:
            (T, 17, 3) 3D 关节坐标。
        """
        from .lifting import run_lifting

        self.load()
        return run_lifting(self._session, seq, window=window, stride=stride)


def engine_status():
    """返回当前可用模型与设备信息，供健康检查接口使用。"""
    try:
        import onnxruntime as ort
        providers = ort.get_available_providers()
    except ImportError:
        providers = []

    return {
        "device": _device(),
        "providers": providers,
        "motionbert": os.path.exists(MOTIONBERT_PATH),
        "rtmpose": "rtmlib（首次运行自动下载）",
    }
