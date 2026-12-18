"""兼容旧启动方式（uvicorn main:app），实际入口为 app.main。"""
from app.main import app

__all__ = ["app"]
