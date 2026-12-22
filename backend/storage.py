"""JSON 文件存储：示范模板与评估报告（Demo 级，无需数据库）。"""
import json
import os
import shutil
import time
import uuid

BASE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")
REPORT_DIR = os.path.join(BASE_DIR, "reports")
VIDEO_DIR = os.path.join(BASE_DIR, "videos")
OVERLAY_DIR = os.path.join(BASE_DIR, "overlays")
_ID_OK = set("0123456789abcdef")


def _safe_id(value):
    """校验模板/报告 ID，只接受短十六进制串，避免路径穿越。"""
    text = str(value or "")
    return 8 <= len(text) <= 32 and all(ch in _ID_OK for ch in text)


def _ensure_dirs():
    """确保数据目录存在。"""
    os.makedirs(TEMPLATE_DIR, exist_ok=True)
    os.makedirs(REPORT_DIR, exist_ok=True)
    os.makedirs(VIDEO_DIR, exist_ok=True)
    os.makedirs(OVERLAY_DIR, exist_ok=True)


def _dump(path, obj):
    """以 JSON 写盘，自动将 numpy 数值转为 float。"""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False,
                  default=lambda o: float(o) if hasattr(o, "__float__") else str(o))


def save_template(name, fps, frames, aspect=None):
    """保存示范模板。

    Args:
        name: 模板名称。
        fps: 标称帧率。
        frames: [{"t": 秒, "landmarks": [[x,y,z,vis] x33]}, ...]。
        aspect: 录制画面宽高比 width/height，用于等比归一化。

    Returns:
        新模板 ID。
    """
    _ensure_dirs()
    tid = uuid.uuid4().hex[:12]
    _dump(os.path.join(TEMPLATE_DIR, f"{tid}.json"), {
        "id": tid, "name": name, "fps": fps, "aspect": aspect,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "frame_count": len(frames), "frames": frames,
    })
    return tid


def list_templates():
    """列出全部示范模板（不含关键点明细）。"""
    _ensure_dirs()
    items = []
    for fn in sorted(os.listdir(TEMPLATE_DIR)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(TEMPLATE_DIR, fn), encoding="utf-8") as f:
            d = json.load(f)
        items.append({k: d[k] for k in ("id", "name", "fps", "created_at", "frame_count")})
    return items


def load_template(tid):
    """按 ID 加载完整示范模板，不存在返回 None。"""
    if not _safe_id(tid):
        return None
    path = os.path.join(TEMPLATE_DIR, f"{tid}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def delete_template(tid):
    """按 ID 删除示范模板，返回是否删除成功。"""
    if not _safe_id(tid):
        return False
    path = os.path.join(TEMPLATE_DIR, f"{tid}.json")
    if os.path.exists(path):
        os.remove(path)
        return True
    return False


def save_report(template_id, template_name, result):
    """保存评估报告。

    Args:
        template_id: 对应示范模板 ID。
        template_name: 模板名称（冗余存储，便于列表展示）。
        result: scorer.evaluate_sequence 的返回 dict。

    Returns:
        新报告 ID。
    """
    _ensure_dirs()
    rid = uuid.uuid4().hex[:12]
    _dump(os.path.join(REPORT_DIR, f"{rid}.json"), {
        "id": rid, "template_id": template_id, "template_name": template_name,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "result": result,
    })
    return rid


def list_reports():
    """列出全部报告摘要（按时间倒序）。"""
    _ensure_dirs()
    items = []
    for fn in os.listdir(REPORT_DIR):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(REPORT_DIR, fn), encoding="utf-8") as f:
            d = json.load(f)
        items.append({
            "id": d["id"], "template_name": d["template_name"],
            "created_at": d["created_at"],
            "total": d["result"]["total"], "grade": d["result"]["grade"],
        })
    items.sort(key=lambda x: x["created_at"], reverse=True)
    return items


def load_report(rid):
    """按 ID 加载完整报告，不存在返回 None。"""
    if not _safe_id(rid):
        return None
    path = os.path.join(REPORT_DIR, f"{rid}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def update_report(rid, result):
    """更新已存在报告的评分结果（用于补充视频地址等字段）。"""
    if not _safe_id(rid):
        return False
    path = os.path.join(REPORT_DIR, f"{rid}.json")
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8") as f:
        report = json.load(f)
    report["result"] = result
    _dump(path, report)
    return True


def save_report_videos(rid, teacher_src, student_src, max_bytes=300 * 1024 * 1024):
    """把本次分析的两段原始视频复制到报告目录，供前端同步回放。

    Args:
        rid: 报告 ID。
        teacher_src: 示范视频临时路径。
        student_src: 学员视频临时路径。
        max_bytes: 单个视频的体积上限，超过则跳过保存。

    Returns:
        {"teacher": "/media/...", "student": "/media/..."}，缺失的一侧不出现。
    """
    if not _safe_id(rid):
        return {}
    dest_dir = os.path.join(VIDEO_DIR, rid)
    os.makedirs(dest_dir, exist_ok=True)
    urls = {}
    for role, src in (("teacher", teacher_src), ("student", student_src)):
        if not src or not os.path.exists(src):
            continue
        if os.path.getsize(src) > max_bytes:
            continue
        suffix = os.path.splitext(src)[1].lower() or ".mp4"
        dst = os.path.join(dest_dir, f"{role}{suffix}")
        shutil.copyfile(src, dst)
        urls[role] = f"/media/{rid}/{role}{suffix}"
    return urls


def save_overlay(rid, overlay):
    """保存报告对应的逐帧骨架叠加数据（独立文件，避免报告 JSON 膨胀）。

    Args:
        rid: 报告 ID。
        overlay: scorer3d.build_overlay 的返回 dict。

    Returns:
        是否保存成功。
    """
    _ensure_dirs()
    if not overlay or not _safe_id(rid):
        return False
    _dump(os.path.join(OVERLAY_DIR, f"{rid}.json"), overlay)
    return True


def load_overlay(rid):
    """按报告 ID 读取骨架叠加数据，不存在返回 None。"""
    if not _safe_id(rid):
        return None
    path = os.path.join(OVERLAY_DIR, f"{rid}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)
