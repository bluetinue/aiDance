// 学员区：13-01 课程列表、13-02 课程详情、13-03 录前检测、13-04 录制伴学、13-05 预览、13-06 处理进度、13-07 改进报告
import { api } from "./api.js";
import { Camera, Recorder, countdown, drawSkeleton, fitCanvas, precheckHtml, startPrecheck } from "./camera.js";
import { overlaySkeleton, showDemoModal } from "./demo.js";
import { mountReport } from "./report.js";
import {
  $,
  badge,
  closeModal,
  emptyState,
  esc,
  fmtClock,
  fmtSec,
  freshView,
  openModal,
  poll,
  showError,
  stepper,
  toast,
} from "./ui.js";

const S = "/api/v1/dance/student";
const FRAME_INTERVAL_MS = 400;
const METRICS = [
  ["accuracy", "动作准确度"],
  ["rhythm", "节奏同步"],
  ["extension", "肢体舒展"],
  ["stability", "重心稳定"],
];

function cover(url, cls = "") {
  return `<div class="cover ${cls}" style="${url ? `background-image:url('${esc(url)}')` : ""}"></div>`;
}

export async function coursesView(view, status = "") {
  const courses = await api.get(`${S}/courses`, { status });
  const filters = [["", "全部"], ["not_started", "未开始"], ["learning", "学习中"], ["completed", "已完成"]];
  view.innerHTML = `<div class="page-head"><h2>我的伴学课程</h2><span class="muted">13-01</span></div>
    <div class="tabs">${filters
      .map(([v, l]) => `<a href="#/student/courses${v ? `?status=${v}` : ""}" class="${v === status ? "active" : ""}">${l}</a>`)
      .join("")}</div>${
    courses.length
      ? `<div class="cards">${courses
          .map((c) => {
            const p = c.learning_progress;
            return `<a class="course-card" href="#/student/courses/${c.id}">
              <div class="cover" style="${c.cover_url ? `background-image:url('${esc(c.cover_url)}')` : ""}">${badge(p.status.label)}</div>
              <div class="course-card-body"><h3>${esc(c.name)}</h3>
                <div class="tags"><span class="tag">${esc(c.dance_type)}</span><span class="tag">${esc(c.difficulty)}</span></div>
                <div class="kv"><span>最佳成绩</span><b>${p.best_score ?? "-"}</b></div>
                <div class="kv"><span>学习进度</span><b>${p.reviewed}/${p.total}</b></div>
                <div class="progress thin"><div class="bar" style="width:${p.percent}%"></div></div></div></a>`;
          })
          .join("")}</div>`
      : emptyState("暂无课程")
  }`;
}

export async function courseDetailView(container, courseId) {
  const view = freshView(container);
  const c = await api.get(`${S}/courses/${courseId}`);
  const p = c.learning_progress;
  view.innerHTML = `<div class="page-head"><a class="back" href="#/student/courses">‹ 我的伴学课程</a><h2>${esc(c.name)}</h2>${badge(p.status.label)}</div>
    <div class="tabs"><button data-tab="info">课程信息</button><button data-tab="tasks" class="active">学习任务</button></div>
    <div id="tab-body"></div>`;
  const body = $("#tab-body", view);
  const renderInfo = () => {
    body.innerHTML = `<section class="card info-card">${cover(c.cover_url, "lg")}<div><h3>${esc(c.name)}</h3>
      <div class="tags"><span class="tag">${esc(c.dance_type)}</span><span class="tag">${esc(c.difficulty)}</span></div>
      <div class="kv"><span>授课讲师</span><b>${esc(c.teacher?.display_name || "-")}</b></div>
      <div class="kv"><span>学习进度</span><b>${p.reviewed}/${p.total}（${p.percent}%）</b></div>
      <div class="kv"><span>课程最佳成绩</span><b>${p.best_score ?? "-"}</b></div>
      <p class="desc">${esc(c.description || "暂无介绍")}</p></div></section>`;
  };
  const renderTasks = () => {
    body.innerHTML = c.tasks.length
      ? `<div class="task-list">${c.tasks
          .map(
            (t) => `<div class="task-card card">
              <div class="task-head"><span class="seq">${t.seq}</span><h4>${esc(t.name)}</h4>${badge(t.status.label)}</div>
              <div class="tags"><span class="tag">${esc(t.task_type)}</span><span class="tag">${esc(t.difficulty)}</span><span class="tag">示范时长 ${fmtSec(t.demo_duration_sec)}</span>
                ${t.best_score !== null ? `<span class="tag strong">最佳成绩 ${t.best_score}</span>` : ""}</div>
              <p class="muted">${esc(t.requirement || "")}</p>
              ${t.has_demo ? "" : '<p class="hint">讲师尚未发布示范，暂不能练习</p>'}
              <div class="actions">
                ${t.actions.includes("view_demo") ? `<button class="btn" data-demo="${t.id}">查看示范</button>` : ""}
                ${t.actions.includes("submit_practice") ? `<button class="btn primary" data-practice="${t.id}">提交练习</button>` : ""}
                ${t.actions.includes("view_progress") ? `<a class="btn" href="#/student/submissions/${t.latest_submission_id}">查看进度</a>` : ""}
                ${t.actions.includes("view_report") ? `<a class="btn primary" href="#/student/reports/${t.report_id}">查看报告</a>` : ""}
                ${t.status.code === "in_progress" && t.latest_submission_id ? `<a class="btn ghost" href="#/student/submissions/${t.latest_submission_id}">上次提交</a>` : ""}
              </div></div>`
          )
          .join("")}</div>`
      : emptyState("该课程暂无学习任务");
  };
  const render = (name) => {
    view.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    name === "info" ? renderInfo() : renderTasks();
  };
  render("tasks");
  view.addEventListener("click", (e) => {
    const t = e.target;
    if (t.dataset.tab) render(t.dataset.tab);
    else if (t.dataset.demo) showDemoModal(Number(t.dataset.demo));
    else if (t.dataset.practice) chooseSubmitMode(c.tasks.find((x) => x.id === Number(t.dataset.practice)));
  });
}

function chooseSubmitMode(task) {
  const body = openModal(`提交练习 · ${task.name}`, `
    <div class="choice">
      <button class="choice-item" data-mode="record"><b>现场录制</b><span>录前检测 → 跟随示范录制，实时纠错</span></button>
      <button class="choice-item" data-mode="upload"><b>本地上传</b><span>上传已录好的练习视频</span></button>
    </div>`);
  body.addEventListener("click", (e) => {
    const mode = e.target.closest("[data-mode]")?.dataset.mode;
    if (mode === "record") openPracticeModal(task);
    else if (mode === "upload") openUploadModal(task);
  });
}

export function openUploadModal(task) {
  const body = openModal(`本地上传 · ${task.name}`, `
    <form class="form" id="upload-form">
      <p class="muted">建议上传时长不少于示范时长 ${fmtSec(task.demo_duration_sec)} 的完整练习视频，超出部分不参与评分。</p>
      <input type="file" name="file" accept="video/*" required>
      <button class="btn primary">提交</button>
    </form>`);
  $("#upload-form", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = e.target.file.files[0];
    if (!file) return;
    const btn = e.target.querySelector("button");
    btn.disabled = true;
    btn.textContent = "上传中…";
    try {
      const sub = await api.upload(`${S}/tasks/${task.id}/submissions`, { file: [file, file.name], source: "upload" });
      closeModal();
      location.hash = `#/student/submissions/${sub.id}`;
    } catch (err) {
      showError(err);
      btn.disabled = false;
      btn.textContent = "提交";
    }
  });
}

function metricsHtml() {
  return `<ul class="metrics">${METRICS.map(
    ([k, l]) => `<li data-metric="${k}"><span>${l}</span><div class="progress thin"><div class="bar"></div></div><b>-</b></li>`
  ).join("")}</ul>`;
}

function summaryHtml(s) {
  return `<h4>录制预览 · 指标摘要</h4>
    <div class="score-big sm">${s.preliminary_score ?? "-"}<small>初步评分</small></div>
    <table class="table compact"><thead><tr><th>指标</th><th>权重</th><th>平均</th><th>峰值</th><th>最低</th></tr></thead><tbody>${s.metrics
      .map((m) => `<tr><td>${esc(m.name)}</td><td>${Math.round(m.weight * 100)}%</td><td>${m.avg ?? "-"}</td><td>${m.peak ?? "-"}</td><td>${m.min ?? "-"}</td></tr>`)
      .join("")}</tbody></table>
    <p class="muted">有效识别 ${s.valid_frames} 帧，出画 ${s.out_of_frame_frames} 帧${s.mirrored ? "，已按镜像跟练比对" : ""}。初步评分仅供参考，正式成绩以提交后的完整分析为准。</p>`;
}

// 13-03 录前检测 → 13-04 录制伴学 → 13-05 预览确认
export function openPracticeModal(task) {
  const limit = task.demo_duration_sec;
  const state = { camera: null, stopCheck: null, stopOverlay: null, recorder: null, timer: null, frameTimer: null,
    sessionId: null, inflight: false, started: 0, blob: null, filename: "record.webm", stopping: false };
  const cleanup = () => {
    state.stopCheck?.();
    state.stopOverlay?.();
    clearInterval(state.timer);
    clearInterval(state.frameTimer);
    if (state.recorder) state.recorder.stop();
    state.camera?.close();
  };
  const body = openModal(`现场录制 · ${task.name}`, `
    <div class="practice-layout">
      <div class="stage demo-stage"><video class="demo" playsinline preload="auto"></video><canvas class="demo-overlay"></canvas>
        <span class="stage-label">示范</span></div>
      <div class="stage mirror cam-stage"><video class="cam" playsinline muted></video><canvas class="overlay"></canvas>
        <div class="countdown" hidden></div><span class="stage-label unmirror">我</span>
        <div class="rec-badge unmirror" hidden>● REC <span class="rec-time">00:00</span> / ${fmtClock(limit)}</div>
        <div class="frame-warn unmirror" hidden></div></div>
      <div class="record-side">
        <div id="phase-check"><h4>录前检测</h4>${precheckHtml()}
          <p class="muted">光线、动作出镜、全身入镜三项通过后可开始录制；录制时长上限 ${fmtSec(limit)}。</p>
          <label class="switch"><input type="checkbox" id="std-skeleton" checked> 示范叠加标准骨架</label>
          <button class="btn primary block" id="start" disabled>开始录制</button></div>
        <div id="phase-rec" hidden><h4>实时指标</h4>${metricsHtml()}
          <h4>动作纠正</h4><ul class="corrections"></ul>
          <button class="btn danger block" id="stop">结束录制</button></div>
        <div id="phase-summary" hidden><div id="summary"></div>
          <div class="actions"><button class="btn primary" id="confirm">确认提交</button><button class="btn" id="retake">重新录制</button></div></div>
      </div>
    </div>`, { wide: true, onClose: cleanup });

  const demoVideo = $("video.demo", body);
  const camVideo = $("video.cam", body);
  const overlay = $(".overlay", body);
  const startBtn = $("#start", body);
  const phase = (name) => ["check", "rec", "summary"].forEach((p) => ($(`#phase-${p}`, body).hidden = p !== name));

  const beginCheck = () => {
    phase("check");
    startBtn.disabled = true;
    state.stopCheck = startPrecheck(state.camera, $(".checks", body), overlay, (ok) => (startBtn.disabled = !ok));
  };

  (async () => {
    try {
      const [demo, skeleton] = await Promise.all([
        api.get(`/api/v1/dance/tasks/${task.id}/demo`),
        api.get(`/api/v1/dance/tasks/${task.id}/demo/skeleton`),
      ]);
      demoVideo.src = demo.video_url;
      state.stopOverlay = overlaySkeleton(demoVideo, $(".demo-overlay", body), skeleton, () => $("#std-skeleton", body)?.checked);
      state.camera = new Camera(camVideo);
      await state.camera.open();
      beginCheck();
    } catch (err) {
      showError(err);
    }
  })();

  const updateMetrics = (metrics) => {
    METRICS.forEach(([k]) => {
      const li = $(`[data-metric=${k}]`, body);
      const v = metrics[k];
      li.querySelector(".bar").style.width = `${v}%`;
      li.querySelector(".bar").className = `bar ${v >= 80 ? "ok" : v >= 60 ? "warn" : "bad"}`;
      li.querySelector("b").textContent = Math.round(v);
    });
  };
  const pushCorrection = (c) => {
    const list = $(".corrections", body);
    const li = document.createElement("li");
    li.className = `sev-${c.severity}`;
    li.innerHTML = `<span class="mono">${esc(c.time)}</span>${badge(c.severity_label)}<b>${esc(c.part)} · ${esc(c.problem_type_label)}</b><p>${esc(c.suggestion)}</p>`;
    list.prepend(li);
    while (list.children.length > 6) list.lastChild.remove();
  };

  const sendFrame = async () => {
    if (state.inflight || state.stopping || !state.sessionId) return;
    state.inflight = true;
    const t = (performance.now() - state.started) / 1000;
    try {
      const blob = await state.camera.capture(360, 0.7);
      if (!blob) return;
      const r = await api.upload(`${S}/practice-sessions/${state.sessionId}/frames`, { file: [blob, "f.jpg"], t: t.toFixed(2) });
      if (state.stopping) return;
      const warn = $(".frame-warn", body);
      if (r.ok) {
        warn.hidden = true;
        fitCanvas(overlay, camVideo);
        drawSkeleton(overlay, r.landmarks, { levels: r.levels, srcAspect: state.camera.aspect });
        updateMetrics(r.metrics);
        if (r.correction) pushCorrection(r.correction);
      } else if (r.reason === "out_of_frame") {
        warn.hidden = false;
        warn.textContent = r.message;
        overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
      } else if (r.reason === "time_limit") {
        stopRecording(r.message);
      }
    } catch (err) {
      if (err.code === 40907) stopRecording(err.message);
    } finally {
      state.inflight = false;
    }
  };

  const stopRecording = async (message) => {
    if (state.stopping) return;
    state.stopping = true;
    clearInterval(state.timer);
    clearInterval(state.frameTimer);
    if (message) toast(message, "info");
    demoVideo.pause();
    $(".rec-badge", body).hidden = true;
    $(".frame-warn", body).hidden = true;
    state.filename = state.recorder.filename;
    state.blob = await state.recorder.stop();
    state.recorder = null;
    while (state.inflight) await new Promise((r) => setTimeout(r, 50));
    try {
      const summary = await api.get(`${S}/practice-sessions/${state.sessionId}/summary`);
      $("#summary", body).innerHTML = summaryHtml(summary);
    } catch (err) {
      $("#summary", body).innerHTML = `<p class="hint bad">${esc(err.message)}</p>`;
    }
    phase("summary");
  };

  startBtn.addEventListener("click", async () => {
    state.stopCheck?.();
    startBtn.disabled = true;
    try {
      const s = await api.post(`${S}/practice-sessions`, { task_id: task.id, aspect: state.camera.aspect });
      state.sessionId = s.session_id;
    } catch (err) {
      showError(err);
      beginCheck();
      return;
    }
    await countdown($(".countdown", body));
    phase("rec");
    $(".corrections", body).innerHTML = "";
    state.stopping = false;
    state.recorder = new Recorder(state.camera.stream);
    state.recorder.start();
    state.started = performance.now();
    demoVideo.currentTime = 0;
    demoVideo.play().catch(() => {});
    $(".rec-badge", body).hidden = false;
    state.timer = setInterval(() => {
      const sec = (performance.now() - state.started) / 1000;
      $(".rec-time", body).textContent = fmtClock(sec);
      if (sec >= limit) stopRecording("已到达示范时长上限，自动结束录制");
    }, 250);
    state.frameTimer = setInterval(sendFrame, FRAME_INTERVAL_MS);
  });
  $("#stop", body).addEventListener("click", () => stopRecording());
  $("#retake", body).addEventListener("click", () => {
    state.blob = null;
    state.sessionId = null;
    overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
    demoVideo.currentTime = 0;
    beginCheck();
  });
  $("#confirm", body).addEventListener("click", async (e) => {
    if (!state.blob) return;
    e.target.disabled = true;
    e.target.textContent = "提交中…";
    try {
      const sub = await api.upload(`${S}/tasks/${task.id}/submissions`, {
        file: [state.blob, state.filename],
        source: "record",
        session_id: state.sessionId,
      });
      closeModal();
      location.hash = `#/student/submissions/${sub.id}`;
    } catch (err) {
      showError(err);
      e.target.disabled = false;
      e.target.textContent = "确认提交";
    }
  });
}

async function findTask(courseId, taskId) {
  const c = await api.get(`${S}/courses/${courseId}`);
  return c.tasks.find((t) => t.id === taskId);
}

// 13-06 提交处理中
export async function submissionView(container, submissionId) {
  const view = freshView(container);
  view.innerHTML = `<div class="page-head"><a class="back" id="back-course" href="#/student/courses">‹ 返回课程</a><h2>提交处理中</h2></div>
    <section class="card" id="sub-card"></section>`;
  const card = $("#sub-card", view);
  let current = null;
  let stop = null;
  const EXIT_TEXT = { retry: "重试", re_record: "重新录制", re_upload: "重新上传", back_to_course: "返回课程详情" };
  const start = () => {
    stop?.();
    stop = poll(
      () => api.get(`${S}/submissions/${submissionId}`),
      (s) => {
        current = s;
        $("#back-course", view).href = `#/student/courses/${s.course_id}`;
        const preview = s.preview
          ? `<div class="kv"><span>录制预览初步评分</span><b>${s.preview.preliminary_score ?? "-"}</b></div>` : "";
        let result = "";
        if (s.status.code === "succeeded") {
          result = `<div class="result ok"><div class="result-icon">✓</div><h3>分析完成，改进报告已生成</h3>
            <div class="actions"><a class="btn primary" href="#/student/reports/${s.report_id}">查看报告</a></div></div>`;
        } else if (s.status.code === "failed") {
          result = `<div class="result bad"><div class="result-icon">!</div><h3>处理失败：${esc(s.failure_reason?.label)}</h3>
            <div class="actions">${s.failure_exits
              .map((x, i) => `<button class="btn ${i === 0 ? "primary" : ""}" data-exit="${x}">${EXIT_TEXT[x]}</button>`)
              .join("")}</div></div>`;
        }
        card.innerHTML = `<div class="card-head"><h4>${esc(s.task_name)}</h4>${badge(s.status.label)}<span class="muted">${esc(s.source.label)} · ${esc(s.created_at)}</span></div>
          ${stepper(s.stages, s.progress)}${preview}${result}`;
      },
      (s) => s.status.code !== "processing",
      1500
    );
  };
  start();
  view.addEventListener("click", async (e) => {
    const exit = e.target.dataset.exit;
    if (!exit || !current) return;
    try {
      if (exit === "retry") {
        await api.post(`${S}/submissions/${submissionId}/retry`);
        toast("已重新提交分析", "ok");
        start();
      } else if (exit === "back_to_course") {
        location.hash = `#/student/courses/${current.course_id}`;
      } else {
        const task = await findTask(current.course_id, current.task_id);
        if (exit === "re_record") openPracticeModal(task);
        else openUploadModal(task);
      }
    } catch (err) {
      showError(err);
    }
  });
}

// 13-07 改进报告
export async function reportView(view, reportId) {
  const r = await api.get(`${S}/reports/${reportId}`);
  view.innerHTML = `<div class="page-head"><a class="back" href="#/student/courses/${r.course_id}">‹ 返回课程</a><h2>AI 改进报告</h2></div><div id="report"></div>`;
  mountReport($("#report", view), r);
}
