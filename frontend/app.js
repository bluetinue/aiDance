/* AI 舞蹈学习评估 Demo · 前端逻辑
 * 姿态提取在浏览器端完成（MediaPipe tasks-vision），只把 33 点关键点上送后端。
 */
import { PoseLandmarker, FilesetResolver } from
  "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";

// ---------- 常量 ----------
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";
const WASM_URL =
  "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";
// MediaPipe 33 点骨架连线
const CONNECTIONS = [
  [0,1],[1,2],[2,3],[3,7],[0,4],[4,5],[5,6],[6,8],[9,10],
  [11,12],[11,13],[13,15],[15,17],[15,19],[15,21],[17,19],
  [12,14],[14,16],[16,18],[16,20],[16,22],
  [11,23],[12,24],[23,24],[23,25],[24,26],[25,27],[26,28],
  [27,29],[28,30],[29,31],[30,32],[27,31],[28,32],
];
const $ = (id) => document.getElementById(id);

// 骨架到位程度分级配色：0 到位（绿）/ 1 有偏差（黄）/ 2 明显偏离（红）
const LEVEL_COLORS = ["#2bf07a", "#ffd166", "#ff4d6d"];
const NEUTRAL_BONE = "rgba(150,156,196,0.55)";

// 骨架连线 → 肢体下标，顺序与后端 pose_utils.LIMBS 一致：
// 0 左上臂 1 左前臂 2 右上臂 3 右前臂 4 左大腿 5 左小腿 6 右大腿 7 右小腿
const LIMB_CONN_MAP = {
  "11-13": 0, "13-15": 1, "15-17": 1, "15-19": 1, "15-21": 1, "17-19": 1,
  "12-14": 2, "14-16": 3, "16-18": 3, "16-20": 3, "16-22": 3, "18-20": 3,
  "23-25": 4, "25-27": 5, "27-29": 5, "29-31": 5, "27-31": 5,
  "24-26": 6, "26-28": 7, "28-30": 7, "30-32": 7, "28-32": 7,
};

/** 查询连线所属肢体下标（躯干/头部返回 undefined）。 */
function limbIndex(a, b) {
  return LIMB_CONN_MAP[`${Math.min(a, b)}-${Math.max(a, b)}`];
}

// ---------- 全局状态 ----------
let poseLandmarker = null;
let poseTsBase = 0;    // 时间戳平移量：新视频从 0 开始时整体后移，保持真实帧间隔
let poseTsMapped = 0;  // 上一次已使用的时间戳

/** 生成严格递增的检测时间戳。
 *
 * MediaPipe PoseLandmarker 内部要求帧时间戳单调递增。上传视频的时间戳来自
 * video.currentTime（每段视频都从 0 开始），而摄像头用的是 performance.now()，
 * 两者混用或连续处理多段视频时会触发 "Packet timestamp mismatch"，检测器随后
 * 持续报错、一帧也提不出来。
 *
 * 这里不逐帧强行 +1ms（那会把 16ms 的真实帧间隔压缩成 1ms，导致跟踪丢失），
 * 而是在时间戳回退时整体平移，保留视频自身的帧间隔：
 *   mapped = ts + base；若 mapped 不再递增，则增大 base 使其刚好接续上一帧。
 */
function nextPoseTs(ts) {
  const t = Math.round(ts || 0);
  let mapped = t + poseTsBase;
  if (mapped <= poseTsMapped) {
    poseTsBase += poseTsMapped + 1 - mapped;
    mapped = poseTsMapped + 1;
  }
  poseTsMapped = mapped;
  return mapped;
}
let template = null;          // 当前练习的示范模板
let radarChart = null;
let pendingReportId = null;   // 3D 精评完成后待展示的报告

// ---------- 通用工具 ----------

/** 惰性加载 MediaPipe 姿态模型（约几秒，仅首次）。 */
async function ensurePose() {
  if (poseLandmarker) return poseLandmarker;
  const vision = await FilesetResolver.forVisionTasks(WASM_URL);
  poseLandmarker = await PoseLandmarker.createFromOptions(vision, {
    baseOptions: { modelAssetPath: MODEL_URL, delegate: "GPU" },
    runningMode: "VIDEO",
    numPoses: 1,
  });
  return poseLandmarker;
}

/** 重建姿态检测器，开始新的视频/摄像头会话前调用。
 *
 * 复用同一个 PoseLandmarker 连续处理多段视频时，上一段的目标跟踪状态和时间戳
 * 会残留：新视频往往只输出前十几帧就再也检测不到人（表现为「提取不出动作」）。
 * 这里关闭旧实例并重新创建，同时把时间戳平移量归零。
 */
async function resetPose() {
  if (poseLandmarker) {
    try { poseLandmarker.close(); } catch (_) { /* 旧实例可能已失效 */ }
  }
  poseLandmarker = null;
  poseTsBase = 0;
  poseTsMapped = 0;
  return ensurePose();
}

/** 打开前置摄像头并绑定到 video 元素。 */
async function openCamera(video) {
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { width: 640, height: 480, facingMode: "user" }, audio: false,
  });
  video.srcObject = stream;
  await video.play();
}

/** 在 canvas 上画骨架。
 *
 * @param canvas 目标画布
 * @param lm MediaPipe 33 点（对象或 [x,y,...] 数组）
 * @param color 单色模式下的线条颜色
 * @param levels 8 条肢体的到位等级（0/1/2）；传入后按肢体分段上色
 * @param clear 是否先清空画布（叠加示范 ghost 时传 false）
 */
function drawSkeleton(canvas, lm, color = "#7cffb2", levels = null, clear = true) {
  const ctx = canvas.getContext("2d");
  if (clear) ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!lm) return;
  const pt = (p) => Array.isArray(p) ? p : [p.x, p.y];
  const visible = (p) => p && Number.isFinite(p[0]) && Number.isFinite(p[1]) && p[0] >= 0 && p[1] >= 0;
  ctx.lineCap = "round";
  for (const [a, b] of CONNECTIONS) {
    const pa = pt(lm[a]), pb = pt(lm[b]);
    if (!visible(pa) || !visible(pb)) continue;
    const li = Array.isArray(levels) && levels.length === 8 ? limbIndex(a, b) : undefined;
    ctx.strokeStyle = li === undefined ? (levels ? NEUTRAL_BONE : color) : LEVEL_COLORS[levels[li]];
    ctx.lineWidth = li === undefined ? 2.5 : 5;
    ctx.beginPath();
    ctx.moveTo(pa[0] * canvas.width, pa[1] * canvas.height);
    ctx.lineTo(pb[0] * canvas.width, pb[1] * canvas.height);
    ctx.stroke();
  }
  ctx.fillStyle = "#ffd700";
  for (const p of lm) {
    const xy = pt(p);
    if (!visible(xy)) continue;
    ctx.beginPath();
    ctx.arc(xy[0] * canvas.width, xy[1] * canvas.height, 3.5, 0, Math.PI * 2);
    ctx.fill();
  }
}

/** 把示范帧骨架映射到学员身体坐标系，画成半透明白色虚线 ghost。
 *
 * 映射依据：双髋中点对齐 + 肩髋距离等比缩放，使两具骨架在同一位置重合，
 * 学员可以直接看出自己哪个部位偏离了示范。
 *
 * @param canvas 学员画布（与学员视频同宽高比）
 * @param tplLm 示范帧 33 点
 * @param userLm 学员当前 33 点
 * @param aspect 示范视频宽高比
 */
function drawGhostSkeleton(canvas, tplLm, userLm, aspect) {
  if (!tplLm || !userLm) return;
  const ctx = canvas.getContext("2d");
  const canvasAspect = canvas.width / canvas.height;
  // 以画面高度为 1，把归一化坐标换算成等比物理坐标，避免不同画幅拉伸骨架
  const raw = (lm, i) => {
    const p = lm[i];
    if (!p) return null;
    const x = Array.isArray(p) ? p[0] : p.x;
    const y = Array.isArray(p) ? p[1] : p.y;
    if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0) return null;
    return [x, y];
  };
  const tp = (i) => {
    const p = raw(tplLm, i);
    return p ? [p[0] * aspect, p[1]] : null;
  };
  const sp = (i) => {
    const p = raw(userLm, i);
    return p ? [p[0] * canvasAspect, p[1]] : null;
  };
  const mid = (p, q) => (p && q) ? [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2] : null;
  const tHip = mid(tp(23), tp(24)), tSh = mid(tp(11), tp(12));
  const sHip = mid(sp(23), sp(24)), sSh = mid(sp(11), sp(12));
  if (!tHip || !tSh || !sHip || !sSh) return;
  const tLen = Math.hypot(tSh[0] - tHip[0], tSh[1] - tHip[1]);
  const sLen = Math.hypot(sSh[0] - sHip[0], sSh[1] - sHip[1]);
  if (tLen < 1e-4 || sLen < 1e-4) return;
  const k = sLen / tLen;
  // 物理坐标 → 学员画布像素
  const toPx = (p) => [
    ((p[0] - tHip[0]) * k + sHip[0]) / canvasAspect * canvas.width,
    ((p[1] - tHip[1]) * k + sHip[1]) * canvas.height,
  ];
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,0.62)";
  ctx.lineWidth = 3;
  ctx.lineCap = "round";
  ctx.setLineDash([8, 6]);
  for (const [a, b] of CONNECTIONS) {
    const ta = tp(a), tb = tp(b);
    if (!ta || !tb) continue;
    const pa = toPx(ta), pb = toPx(tb);
    ctx.beginPath();
    ctx.moveTo(pa[0], pa[1]);
    ctx.lineTo(pb[0], pb[1]);
    ctx.stroke();
  }
  ctx.restore();
}

/** 取示范序列中与练习进度最接近的帧。 */
function templateFrameAt(elapsed) {
  if (!template || !template.frames.length) return null;
  const frames = template.frames;
  let lo = 0, hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (frames[mid].t <= elapsed) lo = mid; else hi = mid - 1;
  }
  return frames[lo];
}

/** 画学员骨架：先叠加示范 ghost，再按肢体到位程度分段上色。 */
function drawPracticeSkeleton(lm) {
  const canvas = $("practice-canvas");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!lm) return;
  if (practicing && $("show-ghost").checked && template) {
    const elapsed = practiceUploadMode
      ? $("practice-video").currentTime
      : (performance.now() - practiceT0) / 1000;
    // 优先用后端匹配到的示范帧，保证 ghost 与评分依据完全一致
    const tplFrame = (practiceMatched != null && template.frames[practiceMatched])
      || templateFrameAt(elapsed);
    if (tplFrame) {
      const aspect = template.aspect || videoAspect($("practice-video"));
      drawGhostSkeleton(canvas, tplFrame.landmarks, lm, aspect);
    }
  }
  drawSkeleton(canvas, lm, "#7cffb2", practiceLevels, false);
}

/** 把 MediaPipe 关键点对象序列化为后端约定的数组格式。 */
function packLandmarks(lm) {
  return lm.map((p) => [p.x, p.y, p.z, p.visibility ?? 1]);
}

// ---------- 标签页 ----------
document.querySelectorAll(".tabs button").forEach((btn) => {
  btn.addEventListener("click", async () => {
    // 离开页签前先停掉该页的检测循环：录制页和练习页共用同一个 PoseLandmarker，
    // 两个循环同时跑会互相打断时间戳（一个用 performance.now()、一个用视频时间），
    // 检测器随即报 Packet timestamp mismatch，新视频一帧都提不出来。
    if (btn.dataset.tab !== "record") stopRecordLoop();
    if (btn.dataset.tab !== "practice") stopPracticeLoop();
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab").forEach((s) => s.classList.remove("active"));
    btn.classList.add("active");
    $("tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "practice") await refreshTemplates();
    if (btn.dataset.tab === "deep") await loadDeepStatus();
    if (btn.dataset.tab === "report") {
      await refreshReports(pendingReportId);
      pendingReportId = null;
    }
  });
});

// ==================== ① 老师录示范 ====================
let recordStream = null, recording = false, recordFrames = [], recordT0 = 0, recordLoopOn = false;
let uploadMode = false, lastUploadTs = -1, lastCollectT = -1;
let recordEpoch = 0;  // 切页或重新开始时作废未完成的倒计时

/** 录制页检测主循环：画骨架；摄像头录制或上传视频时收集关键点帧。 */
function recordLoop() {
  if (!recordLoopOn) return;
  const video = $("record-video"), canvas = $("record-canvas");
  if (!poseLandmarker) { requestAnimationFrame(recordLoop); return; }  // 检测器重建中
  if (uploadMode) {
    // 上传视频模式：随视频播放逐帧提取（时间戳必须单调递增）
    if (video.readyState >= 2 && !video.paused && !video.ended) {
      const ts = video.currentTime * 1000;
      if (ts > lastUploadTs) {
        lastUploadTs = ts;
        const res = poseLandmarker.detectForVideo(video, nextPoseTs(ts));
        const lm = res.landmarks && res.landmarks[0];
        drawSkeleton(canvas, lm);
        // 按 ~15fps 抽帧，控制上送数据量
        if (lm && video.currentTime - lastCollectT >= 1 / 15) {
          lastCollectT = video.currentTime;
          recordFrames.push({ t: video.currentTime, landmarks: packLandmarks(lm) });
          $("record-status").textContent =
            `提取中… ${video.currentTime.toFixed(1)}s / ${video.duration.toFixed(1)}s · ${recordFrames.length} 帧`;
        }
      }
    }
  } else if (video.readyState >= 2) {
    // 摄像头模式
    const res = poseLandmarker.detectForVideo(video, nextPoseTs(performance.now()));
    const lm = res.landmarks && res.landmarks[0];
    drawSkeleton(canvas, lm);
    if (recording && lm) {
      recordFrames.push({ t: (performance.now() - recordT0) / 1000, landmarks: packLandmarks(lm) });
      $("record-status").textContent = `录制中… 已采集 ${recordFrames.length} 帧`;
    }
  }
  requestAnimationFrame(recordLoop);
}

/** 停止录制页的检测循环（切走页签时调用）。
 *
 * 循环一旦启动就不会自己退出，切到练习页后它仍在用 performance.now() 时间戳
 * 反复调用共用的检测器，会把练习页基于视频时间的检测彻底打乱。
 * 同时把上传提取模式复位、暂停仍在播放的视频，避免留下半截状态。
 */
function stopRecordLoop() {
  recordEpoch += 1;
  recording = false;
  uploadMode = false;
  const cd = $("record-countdown");
  if (cd) cd.hidden = true;
  if (!recordLoopOn) {
    $("btn-record-start").disabled = false;
    $("btn-record-stop").disabled = true;
    return;
  }
  recordLoopOn = false;
  const v = $("record-video");
  if (v && !v.paused) v.pause();
  $("btn-record-start").disabled = false;
  $("btn-record-stop").disabled = true;
}

$("btn-record-start").addEventListener("click", async () => {
  uploadMode = false;  // 切回摄像头模式
  const v = $("record-video");
  if (v.src) { v.removeAttribute("src"); v.load(); }  // 清掉上次上传的视频
  $("record-status").textContent = "正在加载模型与摄像头…";
  try {
    await resetPose();
    if (!recordStream) {
      await openCamera($("record-video"));
      recordStream = true;
    }
  } catch (e) {
    $("record-status").textContent = "初始化失败：" + e.message;
    return;
  }
  if (!recordLoopOn) { recordLoopOn = true; recordLoop(); }
  // 3-2-1 倒计时后开始记录
  const epoch = ++recordEpoch;
  const cd = $("record-countdown");
  cd.hidden = false;
  for (const n of [3, 2, 1]) {
    cd.textContent = n;
    await new Promise((r) => setTimeout(r, 1000));
    if (epoch !== recordEpoch) {
      cd.hidden = true;
      return;
    }
  }
  cd.hidden = true;
  recordFrames = [];
  recordT0 = performance.now();
  recording = true;
  $("btn-record-start").disabled = true;
  $("btn-record-stop").disabled = false;
});

$("btn-record-stop").addEventListener("click", async () => {
  recording = false;
  $("btn-record-start").disabled = false;
  $("btn-record-stop").disabled = true;
  const name = $("tpl-name").value.trim() || "未命名示范";
  if (recordFrames.length < 10) {
    $("record-status").textContent = "有效帧太少，请重新录制";
    return;
  }
  $("record-status").textContent = "保存中…";
  const resp = await fetch("/api/templates", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, fps: 15, frames: recordFrames, aspect: videoAspect($("record-video")) }),
  });
  if (resp.ok) {
    $("record-status").textContent = `✅ 已保存「${name}」，共 ${recordFrames.length} 帧，可去「实时比对」练习`;
  } else {
    $("record-status").textContent = "保存失败：" + (await resp.json()).detail;
  }
});

// ---------- 上传视频提取动作 ----------
$("video-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  $("record-status").textContent = "正在加载模型…";
  try {
    await resetPose();
  } catch (err) {
    $("record-status").textContent = "模型加载失败：" + err.message;
    return;
  }
  const video = $("record-video"), canvas = $("record-canvas");
  // 释放摄像头占用，切换 video 数据源为上传文件
  if (video.srcObject) {
    video.srcObject.getTracks().forEach((t) => t.stop());
    video.srcObject = null;
    recordStream = null;
  }
  uploadMode = true;
  lastUploadTs = -1; lastCollectT = -1;
  recordFrames = [];
  video.src = URL.createObjectURL(file);
  video.muted = true;
  video.onloadedmetadata = () => {
    // 画布适配视频原始分辨率，保证骨架叠加对齐
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.style.width = "100%";
    canvas.style.height = "100%";
    $("record-status").textContent =
      `已加载「${file.name}」（${video.duration.toFixed(1)}s），正在提取动作…`;
    video.play();
  };
  video.onended = () => finishUpload(file.name);
  if (!recordLoopOn) { recordLoopOn = true; recordLoop(); }
});

/** 上传视频播放完毕后，将提取到的动作序列保存为示范模板。 */
async function finishUpload(fileName) {
  uploadMode = false;
  const name = $("tpl-name").value.trim() || fileName.replace(/\.[^.]+$/, "");
  if (recordFrames.length < 10) {
    $("record-status").textContent = "未提取到有效动作，请换光线好、全身入镜的视频";
    return;
  }
  $("record-status").textContent = "保存中…";
  const resp = await fetch("/api/templates", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, fps: 15, frames: recordFrames, aspect: videoAspect($("record-video")) }),
  });
  if (resp.ok) {
    $("record-status").textContent = `✅ 已从视频提取并保存「${name}」，共 ${recordFrames.length} 帧，可去「实时比对」练习`;
  } else {
    $("record-status").textContent = "保存失败：" + (await resp.json()).detail;
  }
}

// ==================== ② 实时比对 ====================
let ws = null, practicing = false, practiceFrames = [], practiceT0 = 0;
let practiceStream = null, practiceLoopOn = false, teacherLoopOn = false;
let lastSend = 0;
let practiceUploadMode = false, lastPracticeUploadTs = -1;
let practiceLevels = null;    // 最近一帧 8 条肢体的到位等级（0 绿 / 1 黄 / 2 红）
let practiceMatched = null;   // 最近一帧匹配到的示范帧索引（ghost 依据）
let gateActive = false;       // 摄像头模式下是否正在做「全身入镜」检测
let gateStableSince = 0;      // 全身入镜开始稳定的时间戳（0 表示尚未稳定）
let gateLostSince = 0;        // 部位开始缺失的时间戳（0 表示当前完整）
let gateCountdownEnd = 0;     // 倒计时截止时间戳（0 表示未在倒计时）
let gateTemplateId = "";      // 倒计时结束后要启动的示范模板

/** 刷新示范模板下拉框。 */
async function refreshTemplates() {
  const list = await (await fetch("/api/templates")).json();
  const sel = $("tpl-select");
  sel.innerHTML = '<option value="">-- 选择示范模板 --</option>';
  for (const t of list) {
    const opt = document.createElement("option");
    opt.value = t.id;
    opt.textContent = `${t.name}（${t.frame_count} 帧 · ${t.created_at}）`;
    sel.appendChild(opt);
  }
}

/** 读取视频画面宽高比（宽/高），未知时回退 4:3。 */
function videoAspect(video) {
  const w = video.videoWidth || 0, h = video.videoHeight || 0;
  return w > 0 && h > 0 ? w / h : 4 / 3;
}

/** 让示范画布按模板宽高比显示，避免横竖屏混用导致骨架被拉伸。 */
function setTeacherCanvasAspect(tpl) {
  const canvas = $("teacher-canvas");
  const aspect = (tpl && tpl.aspect) || 4 / 3;
  canvas.width = 640;
  canvas.height = Math.round(640 / aspect);
}

/** 示范骨架播放循环：播放进度与学员（摄像头计时/视频时间轴）同步。 */
function teacherLoop() {
  if (!teacherLoopOn) return;
  if (practicing && template) {
    const elapsed = practiceUploadMode
      ? $("practice-video").currentTime
      : (performance.now() - practiceT0) / 1000;
    const frames = template.frames;
    // 二分找到时间戳最接近的示范帧
    let lo = 0, hi = frames.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (frames[mid].t <= elapsed) lo = mid; else hi = mid - 1;
    }
    drawSkeleton($("teacher-canvas"), frames[lo].landmarks, "#00d4ff");
    $("practice-timer").textContent =
      `${elapsed.toFixed(1)}s / ${frames[frames.length - 1].t.toFixed(1)}s`;
    // 摄像头模式下示范播完自动结束；上传视频模式以视频播完为准（onended）
    if (!practiceUploadMode && elapsed > frames[frames.length - 1].t + 0.5) stopPractice();
  }
  requestAnimationFrame(teacherLoop);
}

// ---------- 摄像头就位检测 + 3-2-1 倒计时 ----------

/** 判断单个关键点是否清晰可见且位于画面内（留 2% 边缘余量）。
 *
 * @param lm MediaPipe 33 点
 * @param idx 关键点下标
 */
function pointInFrame(lm, idx) {
  const p = lm && lm[idx];
  if (!p) return false;
  const vis = p.visibility == null ? 1 : p.visibility;
  return vis >= 0.6 && p.x >= 0.02 && p.x <= 0.98 && p.y >= 0.02 && p.y <= 0.98;
}

/** 检查「头部 / 双手 / 双脚」是否都在画面内。
 *
 * 头部取鼻子或任一只耳朵，手部取左右手腕，脚部取左右脚踝。
 *
 * @param lm MediaPipe 33 点，可为空
 * @returns {{head: boolean, hands: boolean, legs: boolean}}
 */
function bodyPartsVisible(lm) {
  return {
    head: !!lm && (pointInFrame(lm, 0) || pointInFrame(lm, 7) || pointInFrame(lm, 8)),
    hands: !!lm && pointInFrame(lm, 15) && pointInFrame(lm, 16),
    legs: !!lm && pointInFrame(lm, 27) && pointInFrame(lm, 28),
  };
}

/** 刷新「头部 / 双手 / 双脚」状态胶囊。 */
function renderGateParts(parts) {
  for (const key of ["head", "hands", "legs"]) {
    const el = $(`gate-${key}`);
    if (el) el.classList.toggle("ok", !!parts[key]);
  }
}

/** 开启就位检测：先等全身入镜稳定，再进入 3-2-1 倒计时。 */
function armPracticeGate(tid) {
  gateActive = true;
  gateTemplateId = tid;
  gateStableSince = 0;
  gateLostSince = 0;
  gateCountdownEnd = 0;
  $("practice-gate").classList.remove("hidden", "counting");
  $("gate-count").textContent = "";
  $("practice-status").textContent = "请全身入镜：头部、双手、双脚都要在画面内";
  renderGateParts({ head: false, hands: false, legs: false });
}

/** 关闭就位检测与倒计时界面。 */
function disarmPracticeGate() {
  gateActive = false;
  gateStableSince = 0;
  gateLostSince = 0;
  gateCountdownEnd = 0;
  $("practice-gate").classList.add("hidden");
  $("practice-gate").classList.remove("counting");
}

/** 启动 3-2-1 倒计时（全身入镜已稳定 0.5 秒）。 */
function startPracticeCountdown() {
  gateCountdownEnd = performance.now() + 3000;
  $("practice-gate").classList.add("counting");
  $("gate-count").textContent = "3";
  $("practice-status").textContent = "检测通过，3 秒后开始…";
}

/** 取消倒计时：倒计时中部位缺失时回到等待状态，需重新稳定 0.5 秒。 */
function cancelPracticeCountdown() {
  gateCountdownEnd = 0;
  gateStableSince = 0;
  gateLostSince = 0;
  $("practice-gate").classList.remove("counting");
  $("gate-count").textContent = "";
  $("practice-status").textContent = "请全身入镜：头部、双手、双脚都要在画面内";
}

/** 倒计时结束：真正建立 WS，示范播放与实时比对从 0 秒同时开始。 */
function finishPracticeCountdown() {
  const tid = gateTemplateId;
  disarmPracticeGate();
  $("practice-status").textContent = "练习即将开始…";
  openPracticeWS(tid);
}

/** 每帧驱动就位检测与倒计时（仅摄像头模式）。
 *
 * @param lm 当前帧 MediaPipe 33 点
 */
function updatePracticeGate(lm) {
  if (!gateActive) return;
  const parts = bodyPartsVisible(lm);
  renderGateParts(parts);
  const ok = parts.head && parts.hands && parts.legs;
  const now = performance.now();

  if (!ok) {
    gateStableSince = 0;
    // 检测偶发丢帧不算“出画”：缺失持续 0.4 秒以上才取消倒计时
    if (!gateLostSince) gateLostSince = now;
    if (gateCountdownEnd && now - gateLostSince >= 400) cancelPracticeCountdown();
    return;
  }
  gateLostSince = 0;
  if (gateCountdownEnd) {
    const left = gateCountdownEnd - now;
    if (left <= 0) { finishPracticeCountdown(); return; }
    $("gate-count").textContent = String(Math.ceil(left / 1000));
    return;
  }
  if (!gateStableSince) gateStableSince = now;
  if (now - gateStableSince >= 500) startPracticeCountdown();
}

/** 练习中出画提示：头/手/脚任一不在画面内时显示黄色提醒（不暂停计时）。 */
function updateLostHint(parts) {
  const el = $("practice-lost");
  if (!el) return;
  el.classList.toggle("hidden", parts.head && parts.hands && parts.legs);
}

/** 学员检测循环：画骨架 + 节流上送关键点（支持摄像头/上传视频两种来源）。 */
function practiceLoop() {
  if (!practiceLoopOn) return;
  const video = $("practice-video");
  if (!poseLandmarker) { requestAnimationFrame(practiceLoop); return; }  // 检测器重建中
  if (practiceUploadMode) {
    // 上传视频模式：随视频播放逐帧提取（时间戳必须单调递增）
    if (video.readyState >= 2 && !video.paused && !video.ended) {
      const ts = video.currentTime * 1000;
      if (ts > lastPracticeUploadTs) {
        lastPracticeUploadTs = ts;
        const res = poseLandmarker.detectForVideo(video, nextPoseTs(ts));
        const lm = res.landmarks && res.landmarks[0];
        drawPracticeSkeleton(lm);
        if (practicing && lm && ws && ws.readyState === 1 && video.currentTime - lastSend > 0.09) {
          lastSend = video.currentTime;
          const frame = { t: video.currentTime, landmarks: packLandmarks(lm) };
          practiceFrames.push(frame);
          ws.send(JSON.stringify({ type: "frame", ...frame }));
        }
      }
    }
  } else if (video.readyState >= 2) {
    // 摄像头模式
    const res = poseLandmarker.detectForVideo(video, nextPoseTs(performance.now()));
    const lm = res.landmarks && res.landmarks[0];
    drawPracticeSkeleton(lm);
    // 未开始前做全身入镜检测与倒计时；开始后检测是否有人出画
    updatePracticeGate(lm);
    if (practicing) updateLostHint(bodyPartsVisible(lm));
    const now = performance.now();
    if (practicing && lm && ws && ws.readyState === 1) {
      const frame = { t: (now - practiceT0) / 1000, landmarks: packLandmarks(lm) };
      practiceFrames.push(frame);
      if (now - lastSend > 90) {   // ~11fps 上送实时帧
        lastSend = now;
        ws.send(JSON.stringify({ type: "frame", ...frame }));
      }
    }
  }
  requestAnimationFrame(practiceLoop);
}

/** 停止练习页的检测循环（切走页签时调用）。
 *
 * 与录制页同理：循环不会自行退出，切到录制页后它会继续用 performance.now()
 * 抢占共用的检测器。若此时还有未结束的练习，先按正常流程收尾（上送帧、生成报告），
 * 避免用户切页后拿不到成绩。
 */
function stopPracticeLoop() {
  if (!practiceLoopOn) return;
  if (practicing) stopPractice();
  disarmPracticeGate();
  practiceLoopOn = false;
  const v = $("practice-video");
  if (v && !v.paused) v.pause();
}

/** 建立练习 WebSocket：start → 实时分数 → finish 生成报告。 */
function openPracticeWS(tid) {
  if (ws) { try { ws.close(); } catch (_) {} }
  ws = new WebSocket(`ws://${location.host}/ws/practice`);
  ws.onopen = () => ws.send(JSON.stringify({
    type: "start", template_id: tid, aspect: videoAspect($("practice-video")),
  }));
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "started") {
      practicing = true;
      practiceFrames = [];
      practiceLevels = null;
      practiceMatched = null;
      practiceT0 = performance.now();
      lastSend = 0;
      $("btn-practice-start").disabled = true;
      $("btn-practice-stop").disabled = false;
      if (practiceUploadMode) {
        $("practice-status").textContent = "视频对比中，正在逐帧评分…";
        $("practice-video").play();
      } else {
        $("practice-status").textContent = "练习中，请跟随左侧示范动作";
      }
    } else if (msg.type === "score") {
      $("live-score").textContent = msg.score;
      $("live-hint").textContent = msg.hint ? "⚠ " + msg.hint : "";
      // 后端下发的逐肢体分级与匹配帧：驱动骨架分段染色 + 示范 ghost 对齐
      practiceLevels = Array.isArray(msg.levels) ? msg.levels : null;
      practiceMatched = Number.isInteger(msg.matched) ? msg.matched : null;
    } else if (msg.type === "report") {
      $("practice-status").textContent = "✅ 报告已生成";
      refreshReports(msg.report_id);
      document.querySelector('[data-tab="report"]').click();
    } else if (msg.type === "error") {
      $("practice-status").textContent = "错误：" + msg.message;
    }
  };
  ws.onclose = () => { practicing = false; };
}

$("btn-practice-start").addEventListener("click", async () => {
  const tid = $("tpl-select").value;
  if (!tid) { $("practice-status").textContent = "请先选择示范模板"; return; }
  // 切回摄像头模式：恢复镜像、清掉上次上传的视频
  practiceUploadMode = false;
  const v = $("practice-video");
  v.closest(".stage").classList.add("mirror");
  if (v.src) { v.removeAttribute("src"); v.load(); }
  $("practice-status").textContent = "正在加载模板、模型与摄像头…";
  template = await (await fetch(`/api/templates/${tid}`)).json();
  setTeacherCanvasAspect(template);
  try {
    await resetPose();
    if (!practiceStream) { await openCamera(v); practiceStream = true; }
  } catch (e) {
    $("practice-status").textContent = "初始化失败：" + e.message;
    return;
  }
  if (!practiceLoopOn) { practiceLoopOn = true; practiceLoop(); }
  if (!teacherLoopOn) { teacherLoopOn = true; teacherLoop(); }
  // 摄像头模式先做全身入镜检测，倒计时 3-2-1 结束才真正开始比对
  armPracticeGate(tid);
});

// ---------- 上传练习视频对比 ----------
$("practice-video-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const tid = $("tpl-select").value;
  if (!tid) {
    $("practice-status").textContent = "请先选择示范模板，再上传练习视频";
    e.target.value = "";
    return;
  }
  $("practice-status").textContent = "正在加载模板与模型…";
  disarmPracticeGate();
  $("practice-lost").classList.add("hidden");
  template = await (await fetch(`/api/templates/${tid}`)).json();
  setTeacherCanvasAspect(template);
  try {
    await resetPose();
  } catch (err) {
    $("practice-status").textContent = "模型加载失败：" + err.message;
    return;
  }
  const video = $("practice-video"), canvas = $("practice-canvas");
  // 释放摄像头占用，切换 video 数据源为上传文件（非自拍，不做镜像）
  if (video.srcObject) {
    video.srcObject.getTracks().forEach((t) => t.stop());
    video.srcObject = null;
    practiceStream = null;
  }
  video.closest(".stage").classList.remove("mirror");
  practiceUploadMode = true;
  lastPracticeUploadTs = -1;
  lastSend = 0;
  practiceFrames = [];
  video.src = URL.createObjectURL(file);
  video.muted = true;
  video.onloadedmetadata = () => {
    // 画布适配视频分辨率；先暂停，等 WS 就绪（started）后再播放
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.style.width = "100%";
    canvas.style.height = "100%";
    video.pause();
    video.currentTime = 0;
    openPracticeWS(tid);
  };
  video.onended = () => stopPractice();   // 视频播完自动生成报告
  if (!practiceLoopOn) { practiceLoopOn = true; practiceLoop(); }
  if (!teacherLoopOn) { teacherLoopOn = true; teacherLoop(); }
});

/** 结束练习：上送完整帧序列，等待后端四维评估报告。 */
async function stopPractice() {
  if (!practicing) return;
  practicing = false;
  practiceLevels = null;
  practiceMatched = null;
  $("practice-lost").classList.add("hidden");
  $("btn-practice-start").disabled = false;
  $("btn-practice-stop").disabled = true;
  $("practice-status").textContent = "正在生成报告…";
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ type: "finish", frames: practiceFrames }));
  }
}
$("btn-practice-stop").addEventListener("click", stopPractice);

// ==================== ③ 评价报告 ====================

/** 拉取报告列表，可选中指定报告。 */
async function refreshReports(selectId = null) {
  const list = await (await fetch("/api/reports")).json();
  const sel = $("report-select");
  sel.innerHTML = '<option value="">-- 选择报告 --</option>';
  for (const r of list) {
    const opt = document.createElement("option");
    opt.value = r.id;
    opt.textContent = `${r.template_name} · ${r.total}分（${r.grade}）· ${r.created_at}`;
    sel.appendChild(opt);
  }
  if (selectId) { sel.value = selectId; await renderReport(selectId); }
  else if (list.length) { sel.value = list[0].id; await renderReport(list[0].id); }
}

/** 渲染报告：总分、等级、雷达图、维度条、改进建议。 */
async function renderReport(rid) {
  if (!rid) return;
  const rep = await (await fetch(`/api/reports/${rid}`)).json();
  const r = rep.result;
  $("report-empty").hidden = true;
  $("report-content").hidden = false;
  $("report-score").textContent = r.total;
  $("report-grade").textContent = r.grade;
  const engineLine = r.engine && r.engine.pose2d
    ? `<br>引擎 ${r.engine.pose2d} + ${r.engine.pose3d}（${r.engine.device}）`
    : "";
  $("report-meta").innerHTML =
    `${rep.template_name}<br>${rep.created_at}<br>` +
    `完成度 ${(r.completion * 100).toFixed(0)}% · 学员 ${r.user_frames} 帧 / 示范 ${r.teacher_frames} 帧` +
    engineLine;

  const dims = [
    ["技术与技巧", r.dims.technique],
    ["韵律", r.dims.rhythm],
    ["艺术表现力", r.dims.art],
    ["完成度", Math.round((r.completion || 0) * 1000) / 10],
  ];
  if (radarChart) radarChart.destroy();
  radarChart = new Chart($("radar"), {
    type: "radar",
    data: {
      labels: dims.map((d) => d[0]),
      datasets: [{
        label: "得分", data: dims.map((d) => d[1]),
        backgroundColor: "rgba(124,92,255,0.25)", borderColor: "#7c5cff",
        pointBackgroundColor: "#00d4ff",
      }],
    },
    options: {
      scales: { r: { min: 0, max: 100, ticks: { display: false },
        grid: { color: "#363970" }, angleLines: { color: "#363970" },
        pointLabels: { color: "#c6c9e6" } } },
      plugins: { legend: { display: false } },
    },
  });

  $("dim-list").innerHTML = dims.map(([name, v]) =>
    `<li>${name} <b>${v}</b><div class="bar"><i style="width:${v}%"></i></div></li>`
  ).join("");

  // 部位得分（3D 报告才有，旧报告自动隐藏）
  const parts = Object.entries(r.part_scores || {});
  $("part-block").hidden = parts.length === 0;
  $("part-list").innerHTML = parts.map(([name, v]) =>
    `<li>${name} <b>${v}</b><div class="bar"><i style="width:${v}%"></i></div></li>`
  ).join("");

  // 关节误差明细：按误差从大到小排列，颜色区分严重程度
  const joints = Object.entries(r.joint_errors || {}).sort((a, b) => b[1] - a[1]);
  $("joint-block").hidden = joints.length === 0;
  $("joint-list").innerHTML = joints.map(([name, deg]) => {
    const lvl = deg >= 15 ? "sev3" : deg >= 8 ? "sev2" : "sev1";
    return `<span class="joint-chip ${lvl}">${name}<b>${deg}°</b></span>`;
  }).join("");

  // 3D 精评报告才有纠错清单，旧报告自动隐藏；按时间顺序排列，便于沿时间轴对照
  const corrections = (r.corrections || []).slice().sort((a, b) => a.start - b.start);
  $("corrections-block").hidden = corrections.length === 0;
  const levelOf = (deg) => (deg >= 25 ? "sev3" : deg >= 15 ? "sev2" : "sev1");
  const labelOf = (deg) => (deg >= 25 ? "严重" : deg >= 15 ? "明显" : "轻微");
  $("correction-list").innerHTML = corrections.map((c, i) =>
    `<li data-start="${c.start}" data-end="${c.end}">` +
    `<span class="corr-idx">${i + 1}</span>` +
    `<b>${c.start.toFixed(1)}-${c.end.toFixed(1)}s</b>` +
    `<em class="corr-part">${c.part}</em>` +
    `<em class="corr-sev ${levelOf(c.peak_deg)}">${labelOf(c.peak_deg)}</em>` +
    `${c.joint} ${c.direction} ${c.peak_deg}° — ${c.advice}</li>`
  ).join("");

  const severe = corrections.filter((c) => c.peak_deg >= 25).length;
  $("correction-summary").textContent = corrections.length
    ? `共 ${corrections.length} 处偏差，其中 ${severe} 处超过 25°`
    : "";

  $("suggest-list").innerHTML = r.suggestions.map((s) => `<li>${s}</li>`).join("");

  bindCompare(r);
  loadCompareOverlay(rid);
}

$("report-select").addEventListener("change", (e) => renderReport(e.target.value));
$("btn-refresh-reports").addEventListener("click", () => refreshReports());
$("btn-seed").addEventListener("click", async () => {
  $("btn-seed").disabled = true;
  $("btn-seed").textContent = "生成中…";
  const resp = await (await fetch("/api/demo/seed", { method: "POST" })).json();
  $("btn-seed").disabled = false;
  $("btn-seed").textContent = "生成演示数据（无需摄像头）";
  await refreshReports(resp.report_id);
});

// ==================== ④ 3D 精评 ====================
const deepFiles = { teacher: null, student: null };
let deepTimer = null;

/** 查询后端 3D 链路状态，展示设备与模型就绪情况。 */
async function loadDeepStatus() {
  try {
    const st = await (await fetch("/api/analyze/status")).json();
    $("deep-engine").textContent =
      `后端设备：${st.device} · 2D RTMPose-x · 3D MotionBERT ` +
      (st.motionbert ? "已就绪" : "缺失（先运行 scripts/fetch_models.py）");
  } catch (e) {
    $("deep-engine").textContent = "无法连接后端：" + e.message;
  }
}

/** 绑定一个视频选择框，选择后更新文件名提示。 */
function bindDeepFile(inputId, labelId, key) {
  $(inputId).addEventListener("change", (e) => {
    deepFiles[key] = e.target.files[0] || null;
    $(labelId).textContent = deepFiles[key] ? deepFiles[key].name : "未选择";
  });
}
bindDeepFile("deep-teacher", "deep-teacher-name", "teacher");
bindDeepFile("deep-student", "deep-student-name", "student");

$("btn-deep-run").addEventListener("click", async () => {
  if (!deepFiles.teacher || !deepFiles.student) {
    $("deep-status").textContent = "请先选择示范视频和学员视频";
    return;
  }
  const btn = $("btn-deep-run");
  const t0 = Date.now();
  btn.disabled = true;
  $("deep-status").textContent = "上传中…";
  deepTimer = setInterval(() => {
    $("deep-status").textContent =
      `分析中… 已用 ${((Date.now() - t0) / 1000).toFixed(0)}s（约 1 分钟视频需 2 分钟）`;
  }, 1000);

  try {
    const fd = new FormData();
    fd.append("teacher", deepFiles.teacher);
    fd.append("student", deepFiles.student);
    fd.append("name", $("deep-name").value.trim() || "3D 精评");
    const resp = await fetch("/api/analyze/pair", { method: "POST", body: fd });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    const r = data.result;
    $("deep-status").textContent =
      `✅ 完成：${r.total} 分（${r.grade}），用时 ${((Date.now() - t0) / 1000).toFixed(0)}s`;
    pendingReportId = data.report_id;
    document.querySelector('[data-tab="report"]').click();
  } catch (err) {
    $("deep-status").textContent = "失败：" + err.message;
  } finally {
    clearInterval(deepTimer);
    btn.disabled = false;
  }
});

// ==================== 报告页：双视频同步对比 ====================
let cmp = null;
let cmpCorrections = [];
let cmpOverlay = null;   // 3D 报告的逐帧骨架叠加数据（旧报告为空）

// H36M-17 骨架连线（3D 精评叠加层用）
const H36M_CONNECTIONS = [
  [0,1],[1,2],[2,3],[0,4],[4,5],[5,6],
  [0,7],[7,8],[8,9],[9,10],
  [8,11],[11,12],[12,13],[8,14],[14,15],[15,16],
];
// 连线 → 9 段骨骼下标：0 左上臂 1 左前臂 2 右上臂 3 右前臂
// 4 左大腿 5 左小腿 6 右大腿 7 右小腿 8 躯干
const H36M_LIMB_MAP = {
  "11-12": 0, "12-13": 1, "14-15": 2, "15-16": 3,
  "4-5": 4, "5-6": 5, "1-2": 6, "2-3": 7,
  "0-1": 8, "0-4": 8, "0-7": 8, "7-8": 8, "8-9": 8, "8-11": 8, "8-14": 8,
};

/** 查询 H36M 连线所属骨骼分段下标（头部返回 undefined）。 */
function h36mLimbIndex(a, b) {
  return H36M_LIMB_MAP[`${Math.min(a, b)}-${Math.max(a, b)}`];
}

/** 拉取 3D 报告的逐帧骨架叠加数据，旧报告或无数据时隐藏叠加层。
 *
 * @param rid 报告 ID
 */
async function loadCompareOverlay(rid) {
  const canvas = $("cmp-overlay");
  cmpOverlay = null;
  canvas.hidden = true;
  try {
    const resp = await fetch(`/api/reports/${rid}/overlay`);
    if (!resp.ok) return;
    const data = await resp.json();
    if (!data || !Array.isArray(data.frames) || !data.frames.length) return;
    cmpOverlay = data;
    canvas.hidden = false;
    syncOverlayCanvas();
    drawCompareOverlay();
  } catch (_) {
    // 叠加层失败不影响报告主体
  }
}

/** 让叠加画布与学员视频的实际可视区域对齐（处理 object-fit: contain 的黑边）。 */
function syncOverlayCanvas() {
  const v = $("cmp-student"), c = $("cmp-overlay");
  if (!v || !c || c.hidden) return;
  const vw = v.videoWidth, vh = v.videoHeight;
  if (!vw || !vh) return;
  c.width = vw;
  c.height = vh;
  const boxW = v.clientWidth, boxH = v.clientHeight;
  if (!boxW || !boxH) return;
  const k = Math.min(boxW / vw, boxH / vh);
  const w = vw * k, h = vh * k;
  c.style.width = `${w}px`;
  c.style.height = `${h}px`;
  c.style.left = `${(boxW - w) / 2}px`;
  c.style.top = `${(boxH - h) / 2}px`;
}

/** 按当前播放时间在学员视频上画骨架：白虚线为示范位置，彩色实线为学员到位程度。 */
function drawCompareOverlay() {
  const canvas = $("cmp-overlay");
  if (!cmpOverlay || !cmp || !canvas || canvas.hidden) return;
  const frames = cmpOverlay.frames;
  const t = cmp.s.currentTime;
  // 二分找到当前时间对应的叠加帧
  let lo = 0, hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (frames[mid].t <= t) lo = mid; else hi = mid - 1;
  }
  const f = frames[lo];
  if (!f) return;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const px = (p) => [p[0] * canvas.width, p[1] * canvas.height];

  // 示范 ghost：半透明白色虚线
  if (f.ghost) {
    ctx.save();
    ctx.strokeStyle = "rgba(255,255,255,0.62)";
    ctx.lineWidth = Math.max(2, canvas.width / 260);
    ctx.lineCap = "round";
    ctx.setLineDash([10, 7]);
    for (const [a, b] of H36M_CONNECTIONS) {
      const pa = px(f.ghost[a]), pb = px(f.ghost[b]);
      ctx.beginPath();
      ctx.moveTo(pa[0], pa[1]);
      ctx.lineTo(pb[0], pb[1]);
      ctx.stroke();
    }
    ctx.restore();
  }

  // 学员骨架：按 9 段骨骼的到位等级分段上色
  if (f.kp) {
    const levels = f.levels || [];
    ctx.lineCap = "round";
    for (const [a, b] of H36M_CONNECTIONS) {
      const li = h36mLimbIndex(a, b);
      const pa = px(f.kp[a]), pb = px(f.kp[b]);
      ctx.strokeStyle = li === undefined || levels[li] === undefined
        ? NEUTRAL_BONE : LEVEL_COLORS[levels[li]];
      ctx.lineWidth = Math.max(3, canvas.width / 150);
      ctx.beginPath();
      ctx.moveTo(pa[0], pa[1]);
      ctx.lineTo(pb[0], pb[1]);
      ctx.stroke();
    }
  }
}

/** 把示范时间映射到 DTW 对齐后的学员时间；没有对齐表时退回同一时刻。 */
function studentTimeForTeacher(teacherT) {
  const align = cmpOverlay && Array.isArray(cmpOverlay.align) ? cmpOverlay.align : null;
  if (!align || !align.length) return teacherT;
  let lo = 0, hi = align.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (align[mid].teacher_t <= teacherT) lo = mid; else hi = mid - 1;
  }
  const cur = align[lo];
  const next = align[Math.min(lo + 1, align.length - 1)];
  if (next === cur || next.teacher_t <= cur.teacher_t) return cur.student_t;
  const span = next.teacher_t - cur.teacher_t;
  const w = Math.min(1, Math.max(0, (teacherT - cur.teacher_t) / span));
  return cur.student_t + w * (next.student_t - cur.student_t);
}

/** 首次使用时初始化播放器元素与事件（只绑定一次）。 */
function initCompare() {
  if (cmp) return cmp;
  cmp = { t: $("cmp-teacher"), s: $("cmp-student"), dragging: false };
  const { t, s } = cmp;

  $("cmp-play").addEventListener("click", async () => {
    if (t.paused) {
      s.currentTime = studentTimeForTeacher(t.currentTime);
      try {
        await t.play();
        await s.play();
      } catch (e) {
        // 浏览器可能拦截自动播放，忽略即可
      }
      $("cmp-play").textContent = "暂停";
      requestAnimationFrame(cmpSyncLoop);
    } else {
      t.pause();
      s.pause();
      $("cmp-play").textContent = "播放";
    }
  });

  $("cmp-seek").addEventListener("input", (e) => {
    if (!t.duration) return;
    cmp.dragging = true;
    const pos = (Number(e.target.value) / 1000) * t.duration;
    t.currentTime = pos;
    s.currentTime = studentTimeForTeacher(pos);
    $("cmp-time").textContent = `${pos.toFixed(1)} / ${t.duration.toFixed(1)}s`;
  });
  $("cmp-seek").addEventListener("change", () => { cmp.dragging = false; });

  $("cmp-sound").addEventListener("change", (e) => {
    t.muted = !e.target.checked;
  });

  t.addEventListener("timeupdate", () => { if (t.paused) cmpUpdate(); });
  // 学员视频元数据/尺寸就绪后，重新对齐叠加画布并补画一帧
  s.addEventListener("loadedmetadata", () => { syncOverlayCanvas(); drawCompareOverlay(); });
  s.addEventListener("seeked", () => drawCompareOverlay());
  window.addEventListener("resize", () => { syncOverlayCanvas(); drawCompareOverlay(); });
  // 视频元数据就绪（含缓存命中）时重建打点，避免 duration 未知导致打点丢失
  t.addEventListener("loadedmetadata", () => {
    $("cmp-time").textContent = `0.0 / ${(t.duration || 0).toFixed(1)}s`;
    cmpBuildMarkers(t.duration);
    cmpUpdate();
  });
  t.addEventListener("durationchange", () => cmpBuildMarkers(t.duration));
  t.addEventListener("ended", () => {
    s.pause();
    $("cmp-play").textContent = "播放";
  });

  // 点击纠错条目或时间轴标记，跳到对应时间点
  const jumpTo = (pos, idx) => {
    // 选中的条目单独高亮，避免多条区间重叠时看不清点的是哪一条
    (cmp.items || []).forEach((li, i) => li.classList.toggle("selected", i === idx));
    if (!t.dataset.src) return;
    // 直接定位到偏差起始帧，避免回退 0.3s 落到上一条区间导致高亮错位
    const at = Math.max(0, pos);
    t.currentTime = at;
    s.currentTime = studentTimeForTeacher(at);
    $("cmp-play").textContent = "暂停";
    t.play();
    s.play();
    cmpUpdate();
    requestAnimationFrame(cmpSyncLoop);
  };
  $("correction-list").addEventListener("click", (e) => {
    const li = e.target.closest("li[data-start]");
    if (!li) return;
    const idx = [...$("correction-list").children].indexOf(li);
    jumpTo(parseFloat(li.dataset.start), idx);
  });
  $("cmp-markers").addEventListener("click", (e) => {
    const mark = e.target.closest(".cmp-mark");
    if (mark) jumpTo(parseFloat(mark.dataset.start), Number(mark.dataset.index));
  });
  return cmp;
}

/** 按纠错清单在时间轴上打点，编号与下方列表一一对应。 */
function cmpBuildMarkers(duration) {
  const wrap = $("cmp-markers");
  wrap.innerHTML = "";
  if (!duration || !cmpCorrections.length) return;
  cmpCorrections.forEach((c, i) => {
    const pct = Math.min(98.5, Math.max(1.5, (c.start / duration) * 100));
    const level = c.peak_deg >= 25 ? "sev3" : c.peak_deg >= 15 ? "sev2" : "sev1";
    const mark = document.createElement("button");
    mark.className = `cmp-mark ${level}`;
    mark.style.left = `${pct}%`;
    mark.dataset.start = c.start;
    mark.dataset.index = i;
    mark.title = `${i + 1}. ${c.joint} ${c.start.toFixed(1)}-${c.end.toFixed(1)}s，`
      + `${c.direction} ${c.peak_deg.toFixed(0)}°：${c.advice}`;
    mark.textContent = String(i + 1);
    wrap.appendChild(mark);
  });
}

/** 刷新进度条与时间显示，并高亮当前所处的纠错区间。 */
function cmpUpdate() {
  const d = cmp.t.duration || 0;
  const t = cmp.t.currentTime;
  if (!cmp.dragging && d) {
    $("cmp-seek").value = String(Math.round((t / d) * 1000));
    $("cmp-time").textContent = `${t.toFixed(1)} / ${d.toFixed(1)}s`;
  }
  (cmp.items || []).forEach((li) => {
    const s = parseFloat(li.dataset.start);
    const e = parseFloat(li.dataset.end);
    li.classList.toggle("active", t >= s - 0.05 && t <= e + 0.05);
  });
  drawCompareOverlay();
}

/** 播放中以示范为主时钟，持续修正学员视频的漂移。 */
function cmpSyncLoop() {
  if (!cmp || cmp.t.paused) return;
  if (!cmp.dragging) {
    const target = studentTimeForTeacher(cmp.t.currentTime);
    if (Math.abs(cmp.s.currentTime - target) > 0.12) {
      cmp.s.currentTime = target;
    }
    cmpUpdate();
  }
  requestAnimationFrame(cmpSyncLoop);
}

/** 根据报告内容装载/隐藏双视频对比区。 */
function bindCompare(report) {
  initCompare();
  const block = $("compare-block");
  const videos = (report && report.videos) || {};
  const ready = Boolean(videos.teacher && videos.student);
  block.hidden = !ready;

  cmp.t.pause();
  cmp.s.pause();
  $("cmp-play").textContent = "播放";

  // 纠错清单是打点与高亮的依据
  cmpCorrections = (report && report.corrections) || [];
  cmp.items = [...document.querySelectorAll("#correction-list li")];
  cmp.items.forEach((li) => li.classList.remove("active", "selected"));

  if (!ready) {
    cmpOverlay = null;
    $("cmp-overlay").hidden = true;
    cmp.t.removeAttribute("src");
    cmp.s.removeAttribute("src");
    cmp.t.dataset.src = "";
    cmp.s.dataset.src = "";
    $("cmp-markers").innerHTML = "";
    $("cmp-time").textContent = "0.0 / 0.0s";
    return;
  }

  if (cmp.t.dataset.src !== videos.teacher) {
    cmp.t.dataset.src = videos.teacher;
    cmp.t.src = videos.teacher;
    cmp.t.load();
  }
  if (cmp.s.dataset.src !== videos.student) {
    cmp.s.dataset.src = videos.student;
    cmp.s.src = videos.student;
    cmp.s.load();
  }
  cmp.t.currentTime = 0;
  cmp.s.currentTime = 0;
  $("cmp-seek").value = "0";
  // 元数据已就绪（含缓存命中的情况）时立即打点，否则等 loadedmetadata 事件
  if (cmp.t.readyState >= 1) {
    $("cmp-time").textContent = `0.0 / ${(cmp.t.duration || 0).toFixed(1)}s`;
    cmpBuildMarkers(cmp.t.duration);
  } else {
    $("cmp-time").textContent = "加载中…";
  }
}
