// 查看示范浮层（13-02 / 13-09 一致）：示范视频 + 可选标准骨架叠加
import { api } from "./api.js";
import { drawSkeleton, fitCanvas } from "./camera.js";
import { $, esc, fmtSec, openModal, showError } from "./ui.js";

export function nearestFrame(frames, t) {
  let lo = 0;
  let hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].t < t) lo = mid + 1;
    else hi = mid;
  }
  return frames[lo];
}

// 在 video 上方按播放进度叠加标准骨架；返回 stop 函数
export function overlaySkeleton(video, canvas, skeleton, isEnabled = () => true) {
  let raf = 0;
  const loop = () => {
    fitCanvas(canvas, video);
    if (isEnabled() && skeleton?.frames?.length) {
      const f = nearestFrame(skeleton.frames, video.currentTime);
      drawSkeleton(canvas, f.landmarks, { srcAspect: video.videoWidth / Math.max(video.videoHeight, 1), color: "#a78bfa" });
    } else {
      canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    }
    raf = requestAnimationFrame(loop);
  };
  loop();
  return () => cancelAnimationFrame(raf);
}

export async function showDemoModal(taskId) {
  try {
    const demo = await api.get(`/api/v1/dance/tasks/${taskId}/demo`);
    const body = openModal(`示范视频 · ${demo.task_name}`, `
      <div class="demo-modal">
        <div class="stage"><video src="${esc(demo.video_url)}" controls playsinline></video><canvas></canvas></div>
        <div class="demo-meta"><span class="tag">${esc(demo.task_type)}</span><span class="tag">示范时长 ${fmtSec(demo.demo_duration_sec)}</span>
          <span class="tag">视频 ${fmtSec(demo.video_duration_sec)}</span>
          <label class="switch"><input type="checkbox" id="skeleton-toggle"> 叠加标准骨架</label></div>
      </div>`, { onClose: () => stop?.() });
    let skeleton = null;
    let stop = null;
    const video = $("video", body);
    const canvas = $("canvas", body);
    $("#skeleton-toggle", body).addEventListener("change", async (e) => {
      if (e.target.checked && !skeleton) {
        try {
          skeleton = await api.get(`/api/v1/dance/tasks/${taskId}/demo/skeleton`);
        } catch (err) {
          showError(err);
          e.target.checked = false;
          return;
        }
      }
      if (!stop) stop = overlaySkeleton(video, canvas, skeleton, () => $("#skeleton-toggle", body)?.checked);
    });
  } catch (err) {
    showError(err);
  }
}
