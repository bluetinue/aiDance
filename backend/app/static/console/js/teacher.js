// 讲师区：13-08 课程列表、13-09 课程详情、13-10 录制/上传示范、13-11 检测中、13-12 检测结果
import { api } from "./api.js";
import { Camera, Recorder, countdown, precheckHtml, startPrecheck } from "./camera.js";
import { showDemoModal } from "./demo.js";
import { $, badge, closeModal, emptyState, esc, fmtClock, fmtSec, freshView, openModal, poll, showError, stepper, toast } from "./ui.js";

const T = "/api/v1/dance/teacher";

function courseTags(c) {
  return `<div class="tags"><span class="tag">${esc(c.dance_type)}</span><span class="tag">${esc(c.difficulty)}</span>${
    c.demo_duration_total_sec !== undefined ? `<span class="tag">示范 ${fmtSec(c.demo_duration_total_sec)}</span>` : ""
  }</div>`;
}

export async function coursesView(view) {
  const courses = await api.get(`${T}/courses`);
  view.innerHTML = `<div class="page-head"><h2>伴学课程</h2><span class="muted">13-08 · 我负责的课程</span></div>${
    courses.length
      ? `<div class="cards">${courses
          .map((c) => {
            const p = c.material_progress;
            return `<a class="course-card" href="#/teacher/courses/${c.id}">
              <div class="cover" style="${c.cover_url ? `background-image:url('${esc(c.cover_url)}')` : ""}">${badge(p.status.label)}</div>
              <div class="course-card-body"><h3>${esc(c.name)}</h3>${courseTags(c)}
                <div class="kv"><span>任务数</span><b>${c.task_count}</b></div>
                <div class="kv"><span>示范视频</span><b>${p.uploaded}/${p.total} 已上传</b></div>
                <div class="progress thin"><div class="bar" style="width:${p.percent}%"></div></div></div></a>`;
          })
          .join("")}</div>`
      : emptyState("暂无负责的伴学课程，请联系管理员分配")
  }`;
}

export async function courseDetailView(container, courseId, tab = "tasks") {
  const view = freshView(container);
  const c = await api.get(`${T}/courses/${courseId}`);
  const p = c.material_progress;
  view.innerHTML = `<div class="page-head"><a class="back" href="#/teacher/courses">‹ 伴学课程</a><h2>${esc(c.name)}</h2>${badge(p.status.label)}</div>
    <div class="tabs"><button data-tab="info" class="${tab === "info" ? "active" : ""}">课程信息</button>
      <button data-tab="tasks" class="${tab === "tasks" ? "active" : ""}">学习任务</button></div>
    <div id="tab-body"></div>`;
  const body = $("#tab-body", view);
  const renderInfo = () => {
    body.innerHTML = `<section class="card info-card"><div class="cover lg" style="${c.cover_url ? `background-image:url('${esc(c.cover_url)}')` : ""}"></div>
      <div><h3>${esc(c.name)}</h3>${courseTags(c)}
      <div class="kv"><span>课程编码</span><b>${esc(c.code)}</b></div>
      <div class="kv"><span>负责讲师</span><b>${esc(c.teacher?.display_name || "-")}</b></div>
      <div class="kv"><span>示范进度</span><b>${p.uploaded}/${p.total} 已上传</b></div>
      <p class="desc">${esc(c.description || "暂无介绍")}</p></div></section>`;
  };
  const renderTasks = () => {
    body.innerHTML = c.tasks.length
      ? `<div class="task-list">${c.tasks
          .map((t) => {
            const check = t.latest_check;
            let checkLine = "";
            if (check && check.status.code === "checking") {
              checkLine = `<p class="hint info">示范检测中（${check.progress}%）<a href="#/teacher/demo/${check.id}">查看进度</a></p>`;
            } else if (check && check.status.code === "failed") {
              checkLine = `<p class="hint bad">上次检测不合格：${esc(check.failure_reason?.label)}，${esc(check.failure_detail || "")}</p>`;
            }
            const uploading = check && check.status.code === "checking";
            return `<div class="task-card card">
              <div class="task-head"><span class="seq">${t.seq}</span><h4>${esc(t.name)}</h4>${badge(t.material_status.label)}</div>
              <div class="tags"><span class="tag">${esc(t.task_type)}</span><span class="tag">${esc(t.difficulty)}</span><span class="tag">示范时长 ${fmtSec(t.demo_duration_sec)}</span></div>
              <p class="muted">${esc(t.requirement || "")}</p>${checkLine}
              <div class="actions">${
                t.has_demo
                  ? `<button class="btn" data-view="${t.id}">查看示范</button>`
                  : uploading
                  ? ""
                  : `<button class="btn primary" data-record="${t.id}">录制示范</button>
                     <label class="btn">上传示范<input type="file" accept="video/*" data-upload="${t.id}" hidden></label>`
              }</div></div>`;
          })
          .join("")}</div>`
      : emptyState("该课程暂无学习任务");
  };
  const render = (name) => {
    view.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    name === "info" ? renderInfo() : renderTasks();
  };
  render(tab);
  view.addEventListener("click", (e) => {
    const t = e.target;
    if (t.dataset.tab) render(t.dataset.tab);
    else if (t.dataset.view) showDemoModal(Number(t.dataset.view));
    else if (t.dataset.record) {
      const task = c.tasks.find((x) => x.id === Number(t.dataset.record));
      openRecordModal(task);
    }
  });
  view.addEventListener("change", async (e) => {
    const input = e.target;
    if (!input.dataset.upload || !input.files[0]) return;
    await submitDemo(Number(input.dataset.upload), input.files[0], input.files[0].name, "upload");
  });
}

async function submitDemo(taskId, blob, filename, source) {
  try {
    toast("正在上传示范视频…", "info");
    const demo = await api.upload(`${T}/tasks/${taskId}/demo-videos`, { file: [blob, filename], source });
    closeModal();
    location.hash = `#/teacher/demo/${demo.id}`;
  } catch (err) {
    showError(err);
  }
}

// 13-10 录制示范：录前检测 → 3-2-1 倒计时 → 录制（不超过示范时长）→ 预览确认提交
function openRecordModal(task) {
  const limit = task.demo_duration_sec;
  let camera = null;
  let stopCheck = null;
  let recorder = null;
  let timer = null;
  let blob = null;
  const cleanup = () => {
    stopCheck?.();
    clearInterval(timer);
    camera?.close();
  };
  const body = openModal(`录制示范 · ${task.name}`, `
    <div class="record-layout">
      <div class="stage mirror"><video playsinline muted></video><canvas class="overlay"></canvas><div class="countdown" hidden></div>
        <div class="rec-badge" hidden>● REC <span class="rec-time">00:00</span> / ${fmtClock(limit)}</div></div>
      <div class="record-side">
        <h4>录前检测</h4>${precheckHtml()}
        <p class="muted">三项检测全部通过后才能开始录制；录制时长上限为示范时长 ${fmtSec(limit)}。</p>
        <div class="actions col">
          <button class="btn primary" id="rec-start" disabled>开始录制</button>
          <button class="btn danger" id="rec-stop" hidden>结束录制</button>
        </div>
        <div id="rec-preview" hidden><h4>录制预览</h4><video controls playsinline></video>
          <div class="actions"><button class="btn primary" id="rec-submit">提交检测</button><button class="btn" id="rec-retake">重新录制</button></div></div>
      </div>
    </div>`, { wide: true, onClose: cleanup });
  const video = $(".stage video", body);
  const overlay = $(".overlay", body);
  const startBtn = $("#rec-start", body);
  const stopBtn = $("#rec-stop", body);

  const beginCheck = () => {
    stopCheck = startPrecheck(camera, $(".checks", body), overlay, (ok) => {
      startBtn.disabled = !ok;
    });
  };
  const stopRecording = async () => {
    clearInterval(timer);
    stopBtn.hidden = true;
    $(".rec-badge", body).hidden = true;
    blob = await recorder.stop();
    const preview = $("#rec-preview video", body);
    preview.src = URL.createObjectURL(blob);
    $("#rec-preview", body).hidden = false;
  };

  (async () => {
    try {
      camera = new Camera(video);
      await camera.open();
      beginCheck();
    } catch (err) {
      showError(err);
    }
  })();

  startBtn.addEventListener("click", async () => {
    stopCheck?.();
    startBtn.hidden = true;
    await countdown($(".countdown", body));
    recorder = new Recorder(camera.stream);
    recorder.start();
    const started = performance.now();
    $(".rec-badge", body).hidden = false;
    stopBtn.hidden = false;
    timer = setInterval(() => {
      const sec = (performance.now() - started) / 1000;
      $(".rec-time", body).textContent = fmtClock(sec);
      if (sec >= limit) {
        toast("已到达示范时长上限，自动结束录制", "info");
        stopRecording();
      }
    }, 250);
  });
  stopBtn.addEventListener("click", stopRecording);
  $("#rec-retake", body).addEventListener("click", () => {
    $("#rec-preview", body).hidden = true;
    startBtn.hidden = false;
    startBtn.disabled = true;
    blob = null;
    beginCheck();
  });
  $("#rec-submit", body).addEventListener("click", () => {
    if (blob) submitDemo(task.id, blob, recorder.filename, "record");
  });
}

// 13-11 检测中 / 13-12 检测结果
export async function demoCheckView(container, demoId) {
  const view = freshView(container);
  view.innerHTML = `<div class="page-head"><a class="back" href="javascript:history.back()">‹ 返回</a><h2>示范检测</h2></div><section class="card" id="check-card"></section>`;
  const card = $("#check-card", view);
  const CHECK_TEXT = {
    upload: (c) => `视频可解码${c.duration ? `，时长 ${c.duration} 秒` : ""}`,
    light: (c) => `平均亮度 ${c.brightness}（阈值 ${c.threshold}）`,
    presence: (c) => `人体出镜帧占比 ${Math.round(c.person_ratio * 100)}%，全身入镜 ${Math.round(c.full_body_ratio * 100)}%`,
    duration: (c) => `视频 ${c.duration} 秒，至少需 ${c.required} 秒（示范时长 ${c.demo_duration} 秒）`,
  };
  const CHECK_NAME = { upload: "视频文件", light: "光线", presence: "动作出镜", duration: "时长" };
  poll(
    () => api.get(`${T}/demo-videos/${demoId}`),
    (d) => {
      const done = d.status.code !== "checking";
      const checks = Object.entries(d.checks || {})
        .map(([k, c]) => `<li class="${c.passed ? "pass" : "fail"}"><span class="check-dot"></span><b>${CHECK_NAME[k] || k}</b><em>${esc(CHECK_TEXT[k]?.(c) || "")}</em></li>`)
        .join("");
      let result = "";
      if (d.status.code === "passed") {
        result = `<div class="result ok"><div class="result-icon">✓</div><h3>${esc(d.success_title)}</h3>
          <p class="muted">系统已提取标准舞者骨架，示范已发布给学员，不可覆盖。</p>
          ${d.video_url ? `<video src="${esc(d.video_url)}" controls playsinline class="result-video"></video>` : ""}
          <div class="actions"><a class="btn primary" href="#/teacher/courses">返回课程</a><button class="btn" data-view="${d.task_id}">查看示范</button></div></div>`;
      } else if (d.status.code === "failed") {
        result = `<div class="result bad"><div class="result-icon">!</div><h3>检测不合格：${esc(d.failure_reason?.label)}</h3>
          <p>${esc(d.failure_detail || "")}</p><p class="muted">不合格的视频已删除，请调整后重新${d.source.code === "record" ? "录制" : "上传"}。</p>
          <div class="actions"><a class="btn primary" href="javascript:history.back()">重新${d.source.code === "record" ? "录制" : "上传"}</a></div></div>`;
      }
      card.innerHTML = `<div class="card-head"><h4>${done ? "检测结果" : "检测中…"}</h4>${badge(d.status.label)}<span class="muted">${esc(d.source.label)}</span></div>
        ${stepper(d.stages, d.progress)}${checks ? `<ul class="checks">${checks}</ul>` : ""}${result}`;
    },
    (d) => d.status.code !== "checking",
    1500
  );
  view.addEventListener("click", (e) => {
    if (e.target.dataset.view) showDemoModal(Number(e.target.dataset.view));
  });
}
