"""示范标准骨架比对包缓存（按示范素材 ID），避免实时比对逐帧重复加载模板。"""
import threading
from collections import OrderedDict
from typing import Optional

from app.algorithms.companion_realtime import TemplateBundle, build_bundle
from app.storage.file_storage import get_storage

_MAX_ITEMS = 16
_cache: "OrderedDict[int, TemplateBundle]" = OrderedDict()
_lock = threading.Lock()


def get_bundle(demo_video_id: int, template_key: Optional[str]) -> Optional[TemplateBundle]:
    """
    获取示范比对包。

    Args:
        demo_video_id: 示范素材 ID
        template_key: 标准骨架模板存储键

    Returns:
        TemplateBundle；模板缺失返回 None
    """
    with _lock:
        bundle = _cache.get(demo_video_id)
        if bundle is not None:
            _cache.move_to_end(demo_video_id)
            return bundle
    storage = get_storage()
    if not template_key or not storage.exists(template_key):
        return None
    bundle = build_bundle(storage.load_json(template_key))
    with _lock:
        _cache[demo_video_id] = bundle
        while len(_cache) > _MAX_ITEMS:
            _cache.popitem(last=False)
    return bundle
