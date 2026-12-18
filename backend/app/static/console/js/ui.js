// 通用 UI 工具：转义、提示、浮层、标签、步骤条、轮询
export function esc(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function $(selector, root = document) {
  return root.querySelector(selector);
}

export function $all(selector, root = document) {
  return Array.from(root.querySelectorAll(selector));
}

export function toast(message, type = "info", ms = 3200) {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => el.classList.add("leaving"), ms - 300);
  setTimeout(() => el.remove(), ms);
}

export function showError(err) {
  toast(err?.message || String(err), "error", 4500);
}

const TONES = {
  待上传: "muted", 部分上传: "warn", 已发布: "ok", 已上传: "ok",
  未开始: "muted", 学习中: "info", 已完成: "ok", 进行中: "info", 已提交: "warn", 已批阅: "ok",
  检测中: "info", 检测合格: "ok", 检测不合格: "bad",
  处理中: "info", 处理完成: "ok", 处理失败: "bad",
  严重: "bad", 中等: "warn", 轻微: "muted",
  管理员: "bad", 讲师: "info", 学员: "ok",
};

export function badge(label, tone) {
  return `<span class="badge badge-${tone || TONES[label] || "muted"}">${esc(label)}</span>`;
}

export function fmtSec(sec) {
  if (sec === null || sec === undefined) return "-";
  const s = Math.round(Number(sec));
  return s >= 60 ? `${Math.floor(s / 60)} 分 ${s % 60 ? `${s % 60} 秒` : ""}`.trim() : `${s} 秒`;
}

export function fmtClock(sec) {
  const s = Math.max(0, Math.floor(sec));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

export function stepper(stages, progress) {
  const items = stages
    .map(
      (s) => `<li class="step step-${s.state}"><span class="dot">${
        s.state === "done" ? "✓" : s.state === "failed" ? "!" : ""
      }</span><span>${esc(s.label)}</span></li>`
    )
    .join("");
  return `<div class="progress"><div class="bar" style="width:${progress}%"></div></div><ol class="stepper">${items}</ol>`;
}

let modalCloseHook = null;

export function openModal(title, bodyHtml, { wide = false, onClose } = {}) {
  closeModal();
  const root = $("#modal-root");
  root.innerHTML = `<div class="modal-mask"><div class="modal ${wide ? "modal-wide" : ""}">
    <header class="modal-head"><h3>${esc(title)}</h3><button class="icon-btn" data-close>✕</button></header>
    <div class="modal-body">${bodyHtml}</div></div></div>`;
  modalCloseHook = onClose || null;
  $("[data-close]", root).addEventListener("click", closeModal);
  return $(".modal-body", root);
}

export function closeModal() {
  const hook = modalCloseHook;
  modalCloseHook = null;
  if (hook) hook();
  $("#modal-root").innerHTML = "";
}

export function confirmDialog(message) {
  return Promise.resolve(window.confirm(message));
}

// 轮询直到 done(data) 为真；返回 stop 函数。离开页面（hash 变化）自动停止
export function poll(fetcher, onData, done, interval = 1500) {
  let stopped = false;
  let timer = null;
  const hash = location.hash;
  const tick = async () => {
    if (stopped || location.hash !== hash) return;
    try {
      const data = await fetcher();
      if (stopped) return;
      onData(data);
      if (done(data)) return;
    } catch (err) {
      showError(err);
    }
    timer = setTimeout(tick, interval);
  };
  tick();
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}

export function formData(form) {
  const out = {};
  new FormData(form).forEach((v, k) => {
    out[k] = typeof v === "string" ? v.trim() : v;
  });
  return out;
}

// 以新元素替换视图容器，避免重复渲染时事件监听叠加
export function freshView(view) {
  const next = view.cloneNode(false);
  view.replaceWith(next);
  return next;
}

export function emptyState(text) {
  return `<div class="empty">${esc(text)}</div>`;
}
