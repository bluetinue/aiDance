"""AI 舞蹈学习评估系统 Demo · FastAPI 后端入口。

姿态提取由浏览器端 MediaPipe JS 完成，本服务只接收 33 点关键点：
- REST: 示范模板 / 报告的增删查
- WebSocket /ws/practice: 实时比对（逐帧打分）+ 练习结束后的完整四维评估
- /api/demo/seed: 合成演示数据（无需摄像头即可体验报告页）

启动：uvicorn main:app --host 127.0.0.1 --port 8765
"""
import bisect
import json
import math
import os
import tempfile
import time
import uuid

import numpy as np
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import scorer
import storage
from pose3d.filters import one_euro
from pose_utils import JOINTS, landmarks_to_array

app = FastAPI(title="AI 舞蹈学习评估 Demo")

# 实时骨架分级阈值（肢体方向夹角，度）：<15° 到位，15~35° 有偏差，>35° 明显偏离
LIMB_OK_DEG, LIMB_WARN_DEG = 15.0, 35.0


class TemplateIn(BaseModel):
    """示范模板上传体：frames 为 [{"t": 秒, "landmarks": [[x,y,z,vis] x33]}]。"""
    name: str
    fps: float = 15.0
    frames: list
    aspect: float | None = None


class PracticeStartIn(BaseModel):
    """小程序实时练习：创建会话的请求体。"""
    template_id: str
    aspect: float | None = None


# ---------------- 示范模板 ----------------

@app.post("/api/templates")
def create_template(t: TemplateIn):
    """保存老师录制的示范动作（浏览器端已提取好的关键点序列）。"""
    if len(t.frames) < 10:
        raise HTTPException(400, "有效帧太少，请重新录制")
    tid = storage.save_template(t.name, t.fps, t.frames, t.aspect)
    return {"id": tid, "frame_count": len(t.frames)}


@app.get("/api/templates")
def get_templates():
    """列出全部示范模板。"""
    return storage.list_templates()


@app.get("/api/templates/{tid}")
def get_template(tid: str, lite: bool = False):
    """获取示范模板（含关键点序列，用于练习页播放示范骨架）。

    lite=True 时只保留绘制骨架需要的 (x, y) 并保留三位小数，
    体积约降到原来的 1/4，避免公网隧道下加载示范骨架要等十几秒。
    帧数量与顺序不变，前端按匹配到的帧号取用仍然对齐。
    """
    tpl = storage.load_template(tid)
    if not tpl:
        raise HTTPException(404, "模板不存在")
    if not lite:
        return tpl
    frames = []
    for f in tpl.get("frames", []):
        pts = [[round(float(p[0]), 3), round(float(p[1]), 3)] for p in f.get("landmarks", [])]
        frames.append({"t": f.get("t"), "landmarks": pts})
    return {
        "id": tpl.get("id", tid),
        "name": tpl.get("name", ""),
        "fps": tpl.get("fps", 15),
        "aspect": tpl.get("aspect"),
        "frame_count": len(frames),
        "frames": frames,
    }


@app.delete("/api/templates/{tid}")
def remove_template(tid: str):
    """删除示范模板。"""
    if not storage.delete_template(tid):
        raise HTTPException(404, "模板不存在")
    _TPL_BUNDLE_CACHE.pop(tid, None)
    return {"ok": True}


def _extract_template_frames(path, target_fps=10.0, max_seconds=30.0):
    """把一段示范视频逐帧转成模板关键点。

    与实时练习共用 detect_landmarks，保证示范与学员同一套坐标口径；
    没有人的帧直接丢弃，最多取前 30 秒，避免长视频把上传与推理时间拖爆。

    Args:
        path: 本地视频文件路径。
        target_fps: 抽帧目标帧率。
        max_seconds: 分析时长上限（秒）。

    Returns:
        (frames, aspect)：frames 为 [{"t", "landmarks"}]，aspect 为视频宽高比。
    """
    from realtime_pose import (
        begin_video, detect_landmarks, end_video, iter_video_frames, to_template_landmarks,
    )

    frames = []
    aspect = 0.0
    try:
        begin_video()
        for t, frame in iter_video_frames(path, target_fps):
            if t > max_seconds:
                break
            if not aspect:
                h, w = frame.shape[:2]
                aspect = w / h if h else 0.0
            lm = detect_landmarks(frame, stream=True)
            if lm is None:
                continue
            frames.append({"t": round(float(t), 3), "landmarks": to_template_landmarks(lm)})
    finally:
        end_video()
    return frames, aspect


@app.post("/api/templates/video")
async def create_template_from_video(file: UploadFile = File(...), name: str = Form("")):
    """从上传的示范视频自动生成示范模板。

    小程序端没有 MediaPipe，示范视频也统一交给服务端 RTMPose 出点，
    生成的模板可直接用于实时练习的 ghost 叠加与视频比对。

    Args:
        file: 视频文件（相册选择或拍摄）。
        name: 模板名称，留空按时间自动命名。

    Returns:
        {"id", "name", "frame_count", "aspect"}。
    """
    data = await file.read()
    if not data:
        raise HTTPException(400, "上传内容为空")
    suffix = os.path.splitext(file.filename or "video.mp4")[1] or ".mp4"
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        tmp.write(data)
        tmp.close()
        frames, aspect = await run_in_threadpool(_extract_template_frames, tmp.name)
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass
    if len(frames) < 10:
        raise HTTPException(400, "视频里没识别到完整人体，请换一段全身入镜的视频")
    tpl_name = (name or "").strip() or time.strftime("上传-%m%d-%H%M")
    tid = storage.save_template(tpl_name, 10.0, frames, aspect)
    return {"id": tid, "name": tpl_name, "frame_count": len(frames), "aspect": round(aspect, 4)}


# ---------------- 评估报告 ----------------

@app.get("/api/reports")
def get_reports():
    """列出全部评估报告摘要。"""
    return storage.list_reports()


@app.get("/api/reports/{rid}")
def get_report(rid: str):
    """获取完整评估报告。"""
    rep = storage.load_report(rid)
    if not rep:
        raise HTTPException(404, "报告不存在")
    return rep


@app.get("/api/reports/{rid}/overlay")
def get_report_overlay(rid: str):
    """获取 3D 报告的逐帧骨架叠加数据（学员骨架 + 示范 ghost + 分段等级）。"""
    overlay = storage.load_overlay(rid)
    if not overlay:
        raise HTTPException(404, "该报告没有骨架叠加数据")
    return overlay


# ---------------- 演示数据（无摄像头体验） ----------------

def _base_pose():
    """生成 33 点标准站立骨架（图像归一化坐标，z 全 0）。"""
    lm = np.zeros((33, 4))
    lm[:, 3] = 0.99
    pos = {
        0: (0.50, 0.12), 1: (0.47, 0.10), 2: (0.46, 0.10), 3: (0.45, 0.10),
        4: (0.53, 0.10), 5: (0.54, 0.10), 6: (0.55, 0.10),
        7: (0.43, 0.11), 8: (0.57, 0.11), 9: (0.48, 0.15), 10: (0.52, 0.15),
        11: (0.40, 0.30), 12: (0.60, 0.30),
        23: (0.44, 0.56), 24: (0.56, 0.56),
        25: (0.43, 0.76), 26: (0.57, 0.76),
        27: (0.42, 0.95), 28: (0.58, 0.95),
        29: (0.41, 0.97), 30: (0.59, 0.97), 31: (0.42, 1.00), 32: (0.58, 1.00),
    }
    for idx, (x, y) in pos.items():
        lm[idx, 0], lm[idx, 1] = x, y
    return lm


def _set_arm(lm, shoulder_idx, elbow_idx, wrist_idx, theta, bend):
    """按摆动角与肘部弯曲角设置一侧手臂关键点（图像平面内）。

    Args:
        lm: (33, 4) 骨架数组（原地修改）。
        shoulder_idx/elbow_idx/wrist_idx: 肩/肘/腕关键点索引。
        theta: 上臂摆动角（弧度，图像坐标系，0=水平向右，正值向下）。
        bend: 肘部相对上臂的额外弯曲角（弧度）。
    """
    upper, fore = 0.16, 0.16
    sx, sy = lm[shoulder_idx, 0], lm[shoulder_idx, 1]
    lm[elbow_idx, 0] = sx + upper * math.cos(theta)
    lm[elbow_idx, 1] = sy + upper * math.sin(theta)
    lm[wrist_idx, 0] = lm[elbow_idx, 0] + fore * math.cos(theta + bend)
    lm[wrist_idx, 1] = lm[elbow_idx, 1] + fore * math.sin(theta + bend)


def _synth_teacher(fps=12.0, seconds=6.0):
    """合成 6 秒示范序列：双臂波浪摆动 + 腿部轻微起伏。"""
    frames = []
    n = int(fps * seconds)
    for k in range(n):
        t = k / fps
        lm = _base_pose()
        # 左臂：从下垂(90°) 向侧上举(-30°) 正弦摆动，肘部带弯曲变化
        theta_l = math.radians(90 - 120 * (0.5 + 0.5 * math.sin(2 * math.pi * t / 3)))
        bend_l = math.radians(15 + 25 * math.sin(2 * math.pi * t / 1.5))
        _set_arm(lm, 11, 13, 15, theta_l, bend_l)
        # 右臂镜像
        theta_r = math.pi - theta_l
        _set_arm(lm, 12, 14, 16, theta_r, -bend_l)
        # 腿部小幅起伏
        dy = 0.015 * math.sin(2 * math.pi * t / 0.75)
        for idx in (25, 26, 27, 28, 29, 30, 31, 32):
            lm[idx, 1] += dy
        frames.append({"t": t, "landmarks": lm.tolist()})
    return fps, frames


def _synth_student(teacher_frames, fps, speed=1.15, noise=0.008, wrist_drop=0.02):
    """以示范为蓝本合成学员序列：加速、加噪、手臂略低、提前结束。

    Args:
        teacher_frames: 示范帧列表。
        fps: 帧率。
        speed: 学员速度快放倍率（>1 表示比示范快）。
        noise: 关键点高斯噪声幅度。
        wrist_drop: 手腕整体下沉量（模拟"手臂没抬到位"）。

    Returns:
        学员帧列表。
    """
    teacher_lm = np.asarray([f["landmarks"] for f in teacher_frames])  # (T,33,4)
    n_teacher = len(teacher_frames)
    n_student = int(n_teacher / speed * 0.92)  # 少跳一小段，完成度 < 1
    frames = []
    rng = np.random.default_rng(42)
    for k in range(n_student):
        t = k / fps
        # 学员第 t 秒 ≈ 示范第 t*speed 秒，线性插值取示范姿态
        src = min(t * speed, (n_teacher - 1) / fps)
        fi = min(src * fps, n_teacher - 1.001)
        i0 = int(fi)
        frac = fi - i0
        lm = (1 - frac) * teacher_lm[i0] + frac * teacher_lm[min(i0 + 1, n_teacher - 1)]
        lm = lm.copy()
        lm[:, 0] += rng.normal(0, noise, 33)
        lm[:, 1] += rng.normal(0, noise, 33)
        lm[[15, 16], 1] += wrist_drop  # 双手腕下沉
        frames.append({"t": t, "landmarks": lm.tolist()})
    return frames


@app.post("/api/demo/seed")
def seed_demo():
    """生成演示数据：合成示范模板 + 模拟学员练习，直接产出一份评估报告。"""
    fps, teacher_frames = _synth_teacher()
    tid = storage.save_template("演示示范 · 手臂波浪组合", fps, teacher_frames)

    student_frames = _synth_student(teacher_frames, fps)
    t_arrays = [landmarks_to_array(f["landmarks"]) for f in teacher_frames]
    u_arrays = [landmarks_to_array(f["landmarks"]) for f in student_frames]
    result = scorer.evaluate_sequence(
        u_arrays, t_arrays,
        user_times=[f["t"] for f in student_frames],
        teacher_times=[f["t"] for f in teacher_frames],
    )
    rid = storage.save_report(tid, "演示示范 · 手臂波浪组合", result)
    return {"template_id": tid, "report_id": rid, "result": result}


@app.get("/api/health")
def health():
    """健康检查。"""
    return {"status": "ok"}


# ---------------- 实时比对 WebSocket ----------------

@app.websocket("/ws/practice")
async def practice_ws(ws: WebSocket):
    """练习会话：start → 逐帧 frame 打分 → finish 生成完整报告。"""
    await ws.accept()
    state = {"template": None, "tpl_feats": None, "tpl_times": None, "t0": None}
    try:
        while True:
            try:
                msg = json.loads(await ws.receive_text())
            except json.JSONDecodeError:
                await ws.send_text(json.dumps({"type": "error", "message": "消息格式无效"}))
                continue
            mtype = msg.get("type")

            if mtype == "start":
                tpl = storage.load_template(msg.get("template_id", ""))
                if not tpl:
                    await ws.send_text(json.dumps({"type": "error", "message": "模板不存在"}))
                    continue
                t_arrays = [landmarks_to_array(f["landmarks"]) for f in tpl["frames"]]
                teacher_aspect = tpl.get("aspect") or None
                user_aspect = msg.get("aspect") or None
                state.update(
                    template=tpl,
                    tpl_feats=scorer.template_features(t_arrays, teacher_aspect),
                    tpl_arrays=t_arrays,
                    tpl_times=[f["t"] for f in tpl["frames"]],
                    tpl_aspect=teacher_aspect,
                    user_aspect=float(user_aspect) if user_aspect else None,
                    t0=time.time(),
                )
                duration = state["tpl_times"][-1] if state["tpl_times"] else 0
                await ws.send_text(json.dumps({"type": "started", "duration": duration}))

            elif mtype == "frame":
                if not state.get("template"):
                    continue
                try:
                    lm = landmarks_to_array(msg["landmarks"])
                except ValueError:
                    continue
                elapsed = float(msg.get("t", time.time() - state["t0"]))
                # 按时间戳定位示范进度，小窗口匹配容忍抢拍/慢拍
                center = min(
                    bisect.bisect_left(state["tpl_times"], elapsed),
                    max(len(state["tpl_times"]) - 1, 0),
                )
                sim, angle_err, matched, limb_cos = scorer.realtime_match(
                    lm, state["tpl_feats"], center, search=6,
                    aspect=state.get("user_aspect"),
                )
                worst = int(np.argmax(angle_err))
                deg = float(np.degrees(angle_err[worst]))
                hint = None
                if deg > 25:
                    hint = f"{JOINTS[worst][3]}偏差约 {deg:.0f}°"
                # 8 条肢体方向夹角（度）→ 分级：0 到位 / 1 有偏差 / 2 明显偏离
                limb_deg = np.degrees(np.arccos(np.clip(limb_cos, -1.0, 1.0)))
                levels = [
                    0 if d < LIMB_OK_DEG else (1 if d < LIMB_WARN_DEG else 2)
                    for d in limb_deg
                ]
                await ws.send_text(json.dumps({
                    "type": "score", "score": round(100 * sim, 1),
                    "hint": hint, "matched": matched,
                    "limb_deg": [round(float(d), 1) for d in limb_deg],
                    "levels": levels,
                }))

            elif mtype == "finish":
                if not state.get("template"):
                    continue
                u_arrays = []
                u_times = []
                for f in msg.get("frames", []):
                    try:
                        u_arrays.append(landmarks_to_array(f["landmarks"]))
                        u_times.append(float(f.get("t", 0.0)))
                    except (ValueError, TypeError):
                        continue
                result = scorer.evaluate_sequence(
                    u_arrays, state["tpl_arrays"],
                    user_aspect=state.get("user_aspect"),
                    teacher_aspect=state.get("tpl_aspect"),
                    user_times=u_times,
                    teacher_times=state.get("tpl_times"),
                )
                rid = storage.save_report(
                    state["template"]["id"], state["template"]["name"], result
                )
                await ws.send_text(json.dumps({
                    "type": "report", "report_id": rid, "result": result,
                }))
    except WebSocketDisconnect:
        pass


# ---------------- 小程序实时练习（服务端出点） ----------------

# 会话与模板特征的内存缓存：小程序逐帧上传，重复加载模板会拖慢每帧响应
_PRACTICE_SESSIONS: dict[str, dict] = {}
_TPL_BUNDLE_CACHE: dict[str, dict] = {}


def _template_bundle(tid):
    """加载示范模板并缓存预计算特征。

    Args:
        tid: 模板 ID。

    Returns:
        含 template / arrays / feats / times / aspect 的字典；模板不存在返回 None。
    """
    bundle = _TPL_BUNDLE_CACHE.get(tid)
    if bundle is not None:
        return bundle
    tpl = storage.load_template(tid)
    if not tpl:
        return None
    arrays = [landmarks_to_array(f["landmarks"]) for f in tpl["frames"]]
    bundle = {
        "template": tpl,
        "arrays": arrays,
        "feats": scorer.template_features(arrays, tpl.get("aspect") or None),
        "times": [f["t"] for f in tpl["frames"]],
        "aspect": tpl.get("aspect") or None,
    }
    _TPL_BUNDLE_CACHE[tid] = bundle
    return bundle


@app.post("/api/practice/start")
def practice_start(body: PracticeStartIn):
    """为小程序创建实时练习会话。

    小程序端算不出关键点，改为每帧把画面传给服务端，因此会话状态
    （模板特征、起始时间）需要保存在服务端。

    Args:
        body: 模板 ID 与学员画面宽高比。

    Returns:
        {"session_id", "duration", "template_name", "frame_count"}。
    """
    bundle = _template_bundle(body.template_id)
    if not bundle:
        raise HTTPException(404, "模板不存在")
    if len(_PRACTICE_SESSIONS) > 32:
        oldest = min(_PRACTICE_SESSIONS, key=lambda sid: _PRACTICE_SESSIONS[sid].get("t0", 0.0))
        _PRACTICE_SESSIONS.pop(oldest, None)
    sid = uuid.uuid4().hex[:12]
    from realtime_pose import LandmarkSmoother

    _PRACTICE_SESSIONS[sid] = {
        "bundle": bundle,
        "t0": time.time(),
        "aspect": float(body.aspect) if body.aspect else None,
        # 每个会话独立的流式平滑器，压住逐帧出点的抖动
        "smoother": LandmarkSmoother(min_cutoff=1.0, beta=0.015),
    }
    times = bundle["times"]
    return {
        "session_id": sid,
        "duration": times[-1] if times else 0.0,
        "template_name": bundle["template"].get("name", ""),
        "frame_count": len(bundle["arrays"]),
    }


@app.post("/api/practice/frame")
async def practice_frame(
    session_id: str = Form(...),
    file: UploadFile = File(...),
    t: float | None = Form(None),
):
    """接收小程序上传的一帧画面，服务端出点后做实时比对。

    Args:
        session_id: practice_start 返回的会话 ID。
        file: 摄像头抽帧得到的 JPEG 图片。
        t: 学员端自练习开始计算的秒数。

    Returns:
        成功：{"ok": true, "landmarks", "score", "levels", "limb_deg", "matched", "hint"}；
        画面中没有人体：{"ok": false, "reason": "no_person"}。
    """
    sess = _PRACTICE_SESSIONS.get(session_id)
    if not sess:
        raise HTTPException(404, "会话不存在，请重新开始练习")

    from realtime_pose import decode_image, detect_landmarks

    data = await file.read()
    img, aspect = decode_image(data)
    if img is None:
        raise HTTPException(400, "图片解码失败")
    # 关键点提取是 CPU 密集操作，放到线程池，避免阻塞其它请求；
    # stream=True 复用上一帧的人体框，performance 模式下不必每帧跑检测器
    lm = await run_in_threadpool(detect_landmarks, img, True)
    if lm is None:
        return {"ok": False, "reason": "no_person"}
    # 流式 One-Euro 平滑：静止时压抖动，快速动作时自动放行
    smoother = sess.get("smoother")
    if smoother is not None:
        lm = await run_in_threadpool(smoother.update, lm)

    bundle = sess["bundle"]
    elapsed = max(0.0, float(t) if t is not None else time.time() - sess["t0"])
    center = min(bisect.bisect_left(bundle["times"], elapsed), len(bundle["times"]) - 1)
    sim, angle_err, matched, limb_cos = scorer.realtime_match(
        lm, bundle["feats"], center, search=8, aspect=aspect,
    )
    worst = int(np.argmax(angle_err))
    deg = float(np.degrees(angle_err[worst]))
    hint = f"{JOINTS[worst][3]}偏差约 {deg:.0f}°" if deg > 25 else None
    limb_deg = np.degrees(np.arccos(np.clip(limb_cos, -1.0, 1.0)))
    levels = [
        0 if d < LIMB_OK_DEG else (1 if d < LIMB_WARN_DEG else 2)
        for d in limb_deg
    ]
    return {
        "ok": True,
        "landmarks": [[round(float(v), 5) for v in row] for row in lm],
        "score": round(100 * sim, 1),
        "matched": matched,
        "limb_deg": [round(float(d), 1) for d in limb_deg],
        "levels": levels,
        "hint": hint,
    }


def _score_video(path, bundle):
    """对一段学员视频逐帧抽点并与示范模板比对。

    Args:
        path: 本地视频文件路径。
        bundle: _template_bundle 返回的模板包。

    Returns:
        汇总结果：平均分/最高分/等级、8 条肢体平均偏差、逐帧时间线（含每帧骨架坐标，
        供小程序 result 页在视频上叠加骨架 + 示范 ghost）。
    """
    from pose_utils import LIMBS
    from realtime_pose import begin_video, detect_landmarks, end_video, iter_video_frames

    # 第一遍：只出点，不做评分；顺便复用检测框提速
    raw = []
    try:
        begin_video()
        for t, frame in iter_video_frames(path, 10.0):
            lm = detect_landmarks(frame, stream=True)
            if lm is None:
                continue
            h, w = frame.shape[:2]
            raw.append((t, (w / h if h else 1.0), lm))
    finally:
        end_video()

    if not raw:
        return {"analyzed": 0}

    # 第二遍前先整段平滑：逐帧独立出点的抖动会让角度和分数乱跳
    seq = np.stack([r[2] for r in raw], axis=0)
    seq[:, :, :2] = one_euro(seq[:, :, :2], fps=10.0, min_cutoff=1.2, beta=0.02)

    rows = []
    limb_sum = np.zeros(8)
    total = len(bundle["times"])
    tpl_frames = bundle["template"].get("frames", []) if bundle["template"] else []
    for i, (t, aspect, _raw_lm) in enumerate(raw):
        lm = seq[i]
        center = min(bisect.bisect_left(bundle["times"], t), total - 1)
        sim, _err, matched, limb_cos = scorer.realtime_match(
            lm, bundle["feats"], center, search=8, aspect=aspect,
        )
        deg = np.degrees(np.arccos(np.clip(limb_cos, -1.0, 1.0)))
        limb_sum += deg

        # 学员骨架：归一化坐标，RTMPose 没提取到的点写成 [-1, -1]，前端据此跳过
        student_lm = []
        for p in lm:
            if float(p[3]) <= 0:
                student_lm.append([-1.0, -1.0])
            else:
                student_lm.append([round(float(p[0]), 3), round(float(p[1]), 3)])

        # 示范 ghost：取匹配到的示范帧坐标，同样裁成 x/y 3 位小数
        ghost_lm = []
        if 0 <= matched < len(tpl_frames):
            src = tpl_frames[matched]["landmarks"]
            for p in src:
                if float(p[0]) < -0.5 or len(p) < 2:
                    ghost_lm.append([-1.0, -1.0])
                else:
                    ghost_lm.append([round(float(p[0]), 3), round(float(p[1]), 3)])

        rows.append({
            "t": round(float(t), 2),
            "score": round(float(100 * sim), 1),
            "levels": [
                0 if d < LIMB_OK_DEG else (1 if d < LIMB_WARN_DEG else 2)
                for d in deg
            ],
            "lm": student_lm,
            "ghost": ghost_lm,
        })

    if not rows:
        return {"analyzed": 0}

    scores = [r["score"] for r in rows]
    avg_deg = limb_sum / len(rows)
    limbs = []
    for i, (_, _, name) in enumerate(LIMBS):
        d = float(avg_deg[i])
        limbs.append({
            "name": name,
            "deg": round(d, 1),
            "level": 0 if d < LIMB_OK_DEG else (1 if d < LIMB_WARN_DEG else 2),
        })
    avg = float(np.mean(scores))
    worst = max(limbs, key=lambda x: x["deg"])
    if avg >= 90:
        grade = "优秀"
    elif avg >= 75:
        grade = "良好"
    elif avg >= 60:
        grade = "及格"
    else:
        grade = "需努力"
    return {
        "analyzed": len(rows),
        "duration": round(rows[-1]["t"], 2),
        "avg_score": round(avg, 1),
        "best_score": round(float(max(scores)), 1),
        "grade": grade,
        "limbs": limbs,
        "worst": worst["name"],
        "advice": f"主要偏差在{worst['name']}，平均 {worst['deg']:.0f}°",
        "timeline": rows,
        # 示范模板宽高比，供前端在 video 上画 ghost 时做物理坐标对齐
        "aspect": bundle["aspect"] or 1.0,
    }


@app.post("/api/practice/video")
async def practice_video(
    template_id: str = Form(...),
    file: UploadFile = File(...),
):
    """学员上传相册视频，服务端抽帧出点后与示范逐帧比对。

    Args:
        template_id: 对比用的示范模板 ID。
        file: 视频文件（mp4/mov）。

    Returns:
        _score_video 的汇总结果；视频里没有人时返回 400。
    """
    bundle = _template_bundle(template_id)
    if not bundle:
        raise HTTPException(404, "模板不存在")
    data = await file.read()
    if not data:
        raise HTTPException(400, "视频内容为空")
    suffix = os.path.splitext(file.filename or "clip.mp4")[1] or ".mp4"
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        tmp.write(data)
        tmp.close()
        result = await run_in_threadpool(_score_video, tmp.name, bundle)
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
    if not result.get("analyzed"):
        raise HTTPException(400, "视频里没有检测到人体，请换一段全身入镜的视频")
    return result


# ---------------- 3D 精评（RTMPose-x + MotionBERT） ----------------

@app.get("/api/analyze/status")
def analyze_status():
    """返回 3D 精评链路的设备与模型就绪情况。"""
    from pose3d import engine_status

    return engine_status()


@app.post("/api/analyze/pair")
def analyze_pair(
    teacher: UploadFile = File(...),
    student: UploadFile = File(...),
    name: str = Form("3D 精评"),
):
    """上传示范与学员视频，跑 3D 链路并生成评估报告。

    Args:
        teacher: 示范视频文件。
        student: 学员视频文件。
        name: 报告名称。

    Returns:
        {"report_id": 报告 ID, "result": 完整评分结果}。
    """
    import shutil

    import scorer3d
    from pose3d import analyze_video, engine_status

    allowed = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm")
    workdir = tempfile.mkdtemp(prefix="dance3d_")
    paths = {}
    try:
        for key, upload in (("teacher", teacher), ("student", student)):
            suffix = os.path.splitext(upload.filename or "")[1].lower() or ".mp4"
            if suffix not in allowed:
                raise HTTPException(400, f"不支持的视频格式：{suffix}")
            path = os.path.join(workdir, key + suffix)
            upload.file.seek(0)
            with open(path, "wb") as out:
                shutil.copyfileobj(upload.file, out)
            paths[key] = path

        teacher_res = analyze_video(paths["teacher"])
        student_res = analyze_video(paths["student"])
        engine = engine_status()
        engine.update({"pose2d": "RTMPose-x 384x288", "pose3d": "MotionBERT 243f"})
        result = scorer3d.evaluate_3d(student_res, teacher_res, engine=engine)
        rid = storage.save_report("3d", name, result)
        # 逐帧骨架叠加数据单独落盘（报告 JSON 保持精简）
        storage.save_overlay(rid, scorer3d.build_overlay(student_res, teacher_res))
        videos = storage.save_report_videos(rid, paths["teacher"], paths["student"])
        if videos:
            result["videos"] = videos
            storage.update_report(rid, result)
        return {"report_id": rid, "result": result}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        for path in paths.values():
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            os.rmdir(workdir)
        except OSError:
            pass


# ---------------- 前端静态文件（放在最后，避免覆盖 API 路由） ----------------

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")
os.makedirs(storage.VIDEO_DIR, exist_ok=True)
app.mount("/media", StaticFiles(directory=storage.VIDEO_DIR), name="media")
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765)
