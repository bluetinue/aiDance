"""时序滤波工具：One-Euro 平滑与低置信度帧插值。

姿态估计的结果逐帧独立，天然带抖动；直接拿去做角度纠错会大量误报，
所以 2D 与 3D 序列都要先过一遍平滑。
"""
import numpy as np


class _LowPass:
    """一阶低通滤波器，供 One-Euro 内部使用。"""

    def __init__(self):
        self._y = None

    def __call__(self, x, alpha):
        """对单帧值做低通。

        Args:
            x: 当前观测值（标量或数组）。
            alpha: 平滑系数，越小越平滑。

        Returns:
            滤波后的值。
        """
        if self._y is None:
            self._y = x
        else:
            self._y = alpha * x + (1 - alpha) * self._y
        return self._y


def one_euro(data, fps=30.0, min_cutoff=1.0, beta=0.007, d_cutoff=1.0):
    """One-Euro 滤波器：静止时强平滑、快速运动时低延迟。

    Args:
        data: (T, ...) 序列，最后一个维度可多通道，会逐通道独立滤波。
        fps: 采样帧率。
        min_cutoff: 最小截止频率，越小越平滑。
        beta: 速度耦合系数，越大跟随越快。
        d_cutoff: 速度信号的截止频率。

    Returns:
        与输入同形状的平滑序列。
    """
    arr = np.asarray(data, dtype=np.float64)
    if len(arr) < 2:
        return arr.copy()
    out = np.empty_like(arr)
    out[0] = arr[0]
    d_lp = _LowPass()
    x_lp = _LowPass()
    te = 1.0 / max(fps, 1e-6)
    prev = arr[0]
    for i in range(1, len(arr)):
        dx = (arr[i] - prev) / te
        prev = arr[i]
        d_hat = d_lp(dx, _alpha(te, d_cutoff))
        cutoff = min_cutoff + beta * np.abs(d_hat)
        out[i] = x_lp(arr[i], _alpha(te, cutoff))
    return out


def _alpha(dt, cutoff):
    """由截止频率与时间步长计算低通系数（支持数组 cutoff）。"""
    tau = 1.0 / (2.0 * np.pi * np.maximum(cutoff, 1e-6))
    return 1.0 / (1.0 + tau / max(dt, 1e-6))


def fill_low_confidence(points, conf, thresh=0.3):
    """把低置信度帧（遮挡、出画）用相邻帧线性插值补齐。

    Args:
        points: (T, J, D) 关键点序列。
        conf: (T, J) 置信度，0~1。
        thresh: 低于该置信度视为无效。

    Returns:
        (补齐后的 (T, J, D), 有效帧掩码 (T,))。
    """
    pts = np.asarray(points, dtype=np.float64).copy()
    cf = np.asarray(conf, dtype=np.float64)
    if cf.ndim == 2:
        valid = cf.min(axis=1) >= thresh
    else:
        valid = cf >= thresh
    if valid.all() or not valid.any():
        return pts, valid

    idx = np.arange(len(pts))
    good = idx[valid]
    for j in range(pts.shape[1]):
        for d in range(pts.shape[2]):
            pts[:, j, d] = np.interp(idx, good, pts[good, j, d])
    return pts, valid


def moving_average(data, window=5):
    """滑动平均，用于误差曲线这类需要稳定判断的信号。

    Args:
        data: (T,) 或 (T, D)。
        window: 窗口长度（帧）。

    Returns:
        平滑后的序列，长度不变。
    """
    arr = np.asarray(data, dtype=np.float64)
    if window <= 1 or len(arr) < window:
        return arr.copy()
    kernel = np.ones(window) / window
    if arr.ndim == 1:
        return np.convolve(arr, kernel, mode="same")
    out = np.empty_like(arr)
    for d in range(arr.shape[1]):
        out[:, d] = np.convolve(arr[:, d], kernel, mode="same")
    return out
