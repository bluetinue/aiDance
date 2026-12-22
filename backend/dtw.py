"""动态时间规整（DTW）：纯 numpy 实现，带 Sakoe-Chiba 窗口约束。

用于对齐「学员动作序列」与「示范动作序列」——不同人做同一套动作的
速度快慢不同，必须先对齐时间轴，否则相似度评分没有意义。
"""
import numpy as np


def dtw_alignment(a, b, band_ratio=0.25):
    """计算两个特征序列的最优对齐路径。

    Args:
        a: (T1, D) 学员特征序列。
        b: (T2, D) 示范特征序列。
        band_ratio: Sakoe-Chiba 窗口宽度占序列长度的比例，限制最大时间偏移、加速计算。

    Returns:
        (distance, path):
            distance: 按路径长度归一化的平均 DTW 距离；
            path: (L, 2) 的对齐索引对列表 [(a_idx, b_idx), ...]。
    """
    n, m = len(a), len(b)
    if n == 0 or m == 0:
        return 0.0, []
    band = max(int(max(n, m) * band_ratio), abs(n - m) + 1, 5)

    # 逐对欧氏距离代价矩阵（demo 序列较短，直接 broadcasting 即可）
    cost = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)

    acc = np.full((n + 1, m + 1), np.inf)
    acc[0, 0] = 0.0
    for i in range(1, n + 1):
        # 按对角线比例施加窗口约束
        center = i * m / n
        j_start = max(1, int(center - band))
        j_end = min(m, int(center + band) + 1)
        for j in range(j_start, j_end + 1):
            acc[i, j] = cost[i - 1, j - 1] + min(
                acc[i - 1, j], acc[i, j - 1], acc[i - 1, j - 1]
            )

    # 窗口过窄导致不可达时，退化为整矩阵计算；已是全窗口仍不可达则返回空路径
    if np.isinf(acc[n, m]):
        if band_ratio >= 1.0:
            return float("inf"), []
        return dtw_alignment(a, b, band_ratio=1.0)

    # 回溯最优路径
    path = []
    i, j = n, m
    while i > 0 and j > 0:
        path.append((i - 1, j - 1))
        candidates = (acc[i - 1, j - 1], acc[i - 1, j], acc[i, j - 1])
        step = int(np.argmin(candidates))
        if step == 0:
            i, j = i - 1, j - 1
        elif step == 1:
            i -= 1
        else:
            j -= 1
    path.reverse()
    return float(acc[n, m] / max(len(path), 1)), path
