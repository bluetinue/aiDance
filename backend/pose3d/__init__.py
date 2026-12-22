"""3D 姿态评估链路：RTMPose-x（2D）+ MotionBERT（2D→3D）+ 解剖关节角。"""


def analyze_video(*args, **kwargs):
    """延迟导入 3D 管线，避免 2D 服务在未安装 OpenCV 时无法启动。"""
    from .pipeline import analyze_video as _analyze_video

    return _analyze_video(*args, **kwargs)


def engine_status():
    """延迟导入模型状态检查。"""
    from .models import engine_status as _engine_status

    return _engine_status()


__all__ = ["analyze_video", "engine_status"]
