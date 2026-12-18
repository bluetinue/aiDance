// 摄像头、录前检测（13-03 / 13-10）、倒计时、录制与骨架绘制
import { api } from "./api.js";
import { esc } from "./ui.js";

// 与后端 LIMBS 顺序一致：左上臂、左前臂、右上臂、右前臂、左大腿、左小腿、右大腿、右小腿
export const LIMBS = [[11, 13], [13, 15], [12, 14], [14, 16], [23, 25], [25, 27], [24, 26], [26, 28]];
const TORSO = [[11, 12], [23, 24], [11, 23], [12, 24]];
const LEVEL_COLORS = ["#22c55e", "#f59e0b", "#ef4444"];

export class Camera {
  constructor(video) {
    this.video = video;
    this.stream = null;
    this.canvas = document.createElement("canvas");
  }

  async open() {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error("当前浏览器不支持摄像头（需 localhost 或 HTTPS）");
    }
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 720 }, height: { ideal: 1280 }, facingMode: "user" },
        audio: false,
      });
    } catch (err) {
      const messages = {
        NotFoundError: "未检测到摄像头设备",
        NotAllowedError: "摄像头权限被拒绝，请在浏览器地址栏允许访问摄像头",
        NotReadableError: "摄像头被其他程序占用",
      };
      throw new Error(messages[err.name] || `无法打开摄像头：${err.message}`);
    }
    this.video.srcObject = this.stream;
    await this.video.play();
    await new Promise((r) => (this.video.videoWidth ? r() : this.video.addEventListener("loadedmetadata", r, { once: true })));
  }

  get aspect() {
    return this.video.videoWidth / Math.max(this.video.videoHeight, 1);
  }

  capture(maxWidth = 480, quality = 0.75) {
    const v = this.video;
    if (!v.videoWidth) return Promise.resolve(null);
    const scale = Math.min(1, maxWidth / v.videoWidth);
    this.canvas.width = Math.round(v.videoWidth * scale);
    this.canvas.height = Math.round(v.videoHeight * scale);
    this.canvas.getContext("2d").drawImage(v, 0, 0, this.canvas.width, this.canvas.height);
    return new Promise((resolve) => this.canvas.toBlob(resolve, "image/jpeg", quality));
  }

  close() {
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    this.video.srcObject = null;
  }
}

export function fitCanvas(canvas, video) {
  const w = video.clientWidth;
  const h = video.clientHeight;
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
}

// 计算 object-fit: contain 下画面实际区域
function contentRect(canvas, srcAspect) {
  const cw = canvas.width;
  const ch = canvas.height;
  if (!srcAspect) return { x: 0, y: 0, w: cw, h: ch };
  if (cw / ch > srcAspect) {
    const w = ch * srcAspect;
    return { x: (cw - w) / 2, y: 0, w, h: ch };
  }
  const h = cw / srcAspect;
  return { x: 0, y: (ch - h) / 2, w: cw, h };
}

export function drawSkeleton(canvas, landmarks, { levels, srcAspect, color = "#38bdf8", clear = true, alpha = 1 } = {}) {
  const ctx = canvas.getContext("2d");
  if (clear) ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!landmarks) return;
  const r = contentRect(canvas, srcAspect);
  const p = (i) => [r.x + landmarks[i][0] * r.w, r.y + landmarks[i][1] * r.h];
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.lineCap = "round";
  ctx.lineWidth = 4;
  ctx.strokeStyle = "rgba(226,232,240,0.7)";
  TORSO.forEach(([a, b]) => {
    ctx.beginPath();
    ctx.moveTo(...p(a));
    ctx.lineTo(...p(b));
    ctx.stroke();
  });
  LIMBS.forEach(([a, b], i) => {
    ctx.strokeStyle = levels ? LEVEL_COLORS[levels[i] ?? 0] : color;
    ctx.beginPath();
    ctx.moveTo(...p(a));
    ctx.lineTo(...p(b));
    ctx.stroke();
  });
  ctx.fillStyle = "#f8fafc";
  [0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28].forEach((i) => {
    const [x, y] = p(i);
    ctx.beginPath();
    ctx.arc(x, y, 3.5, 0, Math.PI * 2);
    ctx.fill();
  });
  ctx.restore();
}

export function drawGuidePoints(canvas, points, srcAspect) {
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!points) return;
  const r = contentRect(canvas, srcAspect);
  Object.entries(points).forEach(([, pt]) => {
    if (!pt) return;
    ctx.beginPath();
    ctx.arc(r.x + pt[0] * r.w, r.y + pt[1] * r.h, 10, 0, Math.PI * 2);
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 3;
    ctx.stroke();
  });
}

const CHECK_ROWS = [
  ["light", "光线检测"],
  ["presence", "动作出镜"],
  ["full_body", "全身入镜"],
];

export function precheckHtml() {
  return `<ul class="checks">${CHECK_ROWS.map(
    ([k, label]) => `<li data-check="${k}"><span class="check-dot"></span><b>${label}</b><em>等待检测…</em></li>`
  ).join("")}</ul>`;
}

// 录前检测循环：连续两次三项全过才算通过；返回 stop 函数
export function startPrecheck(camera, listEl, overlay, onReady) {
  let stopped = false;
  let passStreak = 0;
  let timer = null;
  const tick = async () => {
    if (stopped) return;
    try {
      const blob = await camera.capture(480, 0.8);
      if (blob) {
        const data = await api.upload("/api/v1/dance/capture-checks", { file: [blob, "frame.jpg"] });
        if (stopped) return;
        CHECK_ROWS.forEach(([k]) => {
          const li = listEl.querySelector(`[data-check="${k}"]`);
          const item = data[k];
          li.className = item.passed ? "pass" : "fail";
          li.querySelector("em").textContent = item.passed
            ? k === "light" ? `亮度 ${data.light.brightness}` : "通过"
            : item.hint;
        });
        fitCanvas(overlay, camera.video);
        drawGuidePoints(overlay, data.keypoints, camera.aspect);
        passStreak = data.all_passed ? passStreak + 1 : 0;
        onReady(passStreak >= 2);
      }
    } catch (err) {
      listEl.querySelector("[data-check=light] em").textContent = esc(err.message);
    }
    timer = setTimeout(tick, 900);
  };
  tick();
  return () => {
    stopped = true;
    clearTimeout(timer);
    overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
  };
}

export function countdown(el, seconds = 3) {
  return new Promise((resolve) => {
    let n = seconds;
    el.hidden = false;
    el.textContent = n;
    const timer = setInterval(() => {
      n -= 1;
      if (n <= 0) {
        clearInterval(timer);
        el.hidden = true;
        resolve();
      } else {
        el.textContent = n;
      }
    }, 1000);
  });
}

export class Recorder {
  constructor(stream) {
    const types = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm", "video/mp4"];
    this.mimeType = types.find((t) => window.MediaRecorder?.isTypeSupported?.(t)) || "";
    this.recorder = new MediaRecorder(stream, this.mimeType ? { mimeType: this.mimeType, videoBitsPerSecond: 2_500_000 } : {});
    this.chunks = [];
    this.recorder.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
  }

  start() {
    this.recorder.start(1000);
  }

  stop() {
    return new Promise((resolve) => {
      if (this.recorder.state === "inactive") return resolve(this.blob());
      this.recorder.onstop = () => resolve(this.blob());
      this.recorder.stop();
    });
  }

  blob() {
    return new Blob(this.chunks, { type: this.mimeType.split(";")[0] || "video/webm" });
  }

  get filename() {
    return this.mimeType.includes("mp4") ? "record.mp4" : "record.webm";
  }
}
