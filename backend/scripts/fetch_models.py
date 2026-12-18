"""下载 3D 链路所需的模型权重。

RTMPose-x 由 rtmlib 在首次推理时自动下载；MotionBERT 的 ONNX 权重
从 HuggingFace 镜像拉取（国内直连 huggingface.co 通常不可用）。
"""
import argparse
import os
import sys
import urllib.request

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.join(BACKEND_DIR, "models")

MIRRORS = [
    "https://hf-mirror.com/bukuroo/MotionBERT-3d-ONNX/resolve/main/motionbert_3d_243.onnx",
    "https://huggingface.co/bukuroo/MotionBERT-3d-ONNX/resolve/main/motionbert_3d_243.onnx",
]


def _progress(count, block, total):
    """下载进度回调。"""
    if total > 0:
        pct = min(count * block / total * 100, 100)
        sys.stdout.write(f"\r下载中… {pct:5.1f}%")
        sys.stdout.flush()


def download(url, dest):
    """从指定 URL 下载到目标路径。

    Args:
        url: 模型地址。
        dest: 保存路径。

    Returns:
        下载后文件大小（字节）；失败时返回 0。
    """
    try:
        tmp = dest + ".part"
        urllib.request.urlretrieve(url, tmp, reporthook=_progress)
        size = os.path.getsize(tmp)
        if size < 50 * 1024 * 1024:
            os.remove(tmp)
            return 0
        os.replace(tmp, dest)
        print()
        return size
    except Exception as exc:  # noqa: BLE001
        print(f"\n失败：{exc}")
        return 0


def main():
    """入口：确保 MotionBERT 权重就位。"""
    parser = argparse.ArgumentParser(description="下载 3D 舞蹈评估模型")
    parser.add_argument("--force", action="store_true", help="已存在时也重新下载")
    args = parser.parse_args()

    os.makedirs(MODEL_DIR, exist_ok=True)
    dest = os.path.join(MODEL_DIR, "motionbert_3d_243.onnx")

    if os.path.exists(dest) and not args.force:
        print(f"已存在：{dest}（{os.path.getsize(dest) / 1e6:.0f} MB）")
    else:
        for url in MIRRORS:
            print(f"尝试：{url}")
            size = download(url, dest)
            if size:
                print(f"完成：{dest}（{size / 1e6:.0f} MB）")
                break
        else:
            print("所有镜像均失败，请手动下载后放到 models/motionbert_3d_243.onnx")
            return 1

    print("RTMPose-x 权重由 rtmlib 首次推理时自动下载，无需手动处理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
