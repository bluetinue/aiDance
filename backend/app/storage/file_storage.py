"""业务文件存储抽象：当前实现为本地磁盘，替换为对象存储时只需实现同一接口。"""
import json
import logging
import os
import shutil
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, BinaryIO, Optional

from app.config.config import settings
from app.core.error_code import ErrorCode
from app.core.exceptions import BusinessException

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 1024 * 1024


class FileStorage(ABC):
    """文件存储接口，存储键（key）为不含前导斜杠的相对路径。"""

    @abstractmethod
    def save_stream(self, stream: BinaryIO, folder: str, suffix: str, max_bytes: int) -> str:
        """保存二进制流，返回存储键。"""

    @abstractmethod
    def save_json(self, folder: str, payload: Any, name: Optional[str] = None) -> str:
        """保存 JSON，返回存储键。"""

    @abstractmethod
    def load_json(self, key: str) -> Any:
        """读取 JSON。"""

    @abstractmethod
    def local_path(self, key: str) -> Path:
        """获取可供 OpenCV 等直接读取的本地路径。"""

    @abstractmethod
    def exists(self, key: Optional[str]) -> bool:
        """存储键对应文件是否存在。"""

    @abstractmethod
    def delete(self, key: Optional[str]) -> None:
        """删除文件，不存在时忽略。"""

    @abstractmethod
    def url(self, key: Optional[str]) -> Optional[str]:
        """获取客户端访问地址。"""


class LocalFileStorage(FileStorage):
    """本地磁盘存储，文件通过 /files 静态路由对外提供。"""

    URL_PREFIX = "/files"

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        """把存储键解析为绝对路径，并防止路径穿越。"""
        path = (self.root / key).resolve()
        if self.root not in path.parents and path != self.root:
            raise BusinessException("非法的文件路径", ErrorCode.BAD_REQUEST)
        return path

    def save_stream(self, stream: BinaryIO, folder: str, suffix: str, max_bytes: int) -> str:
        """
        分块写盘，超过上限立即中止并删除半成品。

        Args:
            stream: 可读二进制流
            folder: 目标子目录
            suffix: 文件后缀（含点）
            max_bytes: 大小上限

        Returns:
            存储键

        Raises:
            BusinessException: 文件为空或超过上限
        """
        key = f"{folder.strip('/')}/{uuid.uuid4().hex}{suffix.lower()}"
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        try:
            with open(path, "wb") as out:
                while True:
                    chunk = stream.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        raise BusinessException(
                            f"文件超过 {max_bytes // (1024 * 1024)}MB 上限", ErrorCode.FILE_TOO_LARGE
                        )
                    out.write(chunk)
        except BusinessException:
            path.unlink(missing_ok=True)
            raise
        except OSError as exc:
            path.unlink(missing_ok=True)
            logger.error(f"文件写入失败: key={key}, err={exc}", exc_info=True)
            raise BusinessException("文件保存失败，请稍后重试", ErrorCode.STORAGE_ERROR) from exc
        if written == 0:
            path.unlink(missing_ok=True)
            raise BusinessException("上传内容为空", ErrorCode.EMPTY_FILE)
        return key

    def save_json(self, folder: str, payload: Any, name: Optional[str] = None) -> str:
        """保存 JSON 文件（numpy 数值自动转 float）。"""
        key = f"{folder.strip('/')}/{name or uuid.uuid4().hex}.json"
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.part")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(
                payload, f, ensure_ascii=False,
                default=lambda o: float(o) if hasattr(o, "__float__") else str(o),
            )
        os.replace(tmp, path)
        return key

    def load_json(self, key: str) -> Any:
        """读取 JSON 文件。"""
        with open(self._resolve(key), encoding="utf-8") as f:
            return json.load(f)

    def local_path(self, key: str) -> Path:
        """本地绝对路径。"""
        return self._resolve(key)

    def exists(self, key: Optional[str]) -> bool:
        """文件是否存在。"""
        return bool(key) and self._resolve(key).is_file()

    def delete(self, key: Optional[str]) -> None:
        """删除文件。"""
        if not key:
            return
        try:
            self._resolve(key).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(f"文件删除失败: key={key}, err={exc}")

    def url(self, key: Optional[str]) -> Optional[str]:
        """静态访问地址。"""
        return f"{self.URL_PREFIX}/{key}" if key else None

    def copy_in(self, src: Path, folder: str) -> str:
        """把已有本地文件复制进存储（演示数据脚本使用）。"""
        key = f"{folder.strip('/')}/{uuid.uuid4().hex}{src.suffix.lower()}"
        dst = self._resolve(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        return key


_storage: Optional[LocalFileStorage] = None


def get_storage() -> LocalFileStorage:
    """获取全局存储实例。"""
    global _storage
    if _storage is None:
        _storage = LocalFileStorage(settings.companion_dir)
    return _storage
