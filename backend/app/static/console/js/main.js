// 自测台入口：路由、账号切换、站内消息
import * as admin from "./admin.js";
import { accounts, api, login } from "./api.js";
import * as student from "./student.js";
import * as teacher from "./teacher.js";
import { $, badge, closeModal, emptyState, esc, formData, freshView, showError, toast } from "./ui.js";

const NAV = {
  admin: [["#/admin/users", "用户管理"], ["#/admin/courses", "课程管理"], ["#/admin/import", "批量导入"]],
  teacher: [["#/teacher/courses", "伴学课程"]],
  student: [["#/student/courses", "我的伴学课程"]],
};
const HOME = { admin: "#/admin/users", teacher: "#/teacher/courses", student: "#/student/courses" };

const ROUTES = [
  [/^#\/admin\/users$/, "admin", (v) => admin.usersView(v)],
  [/^#\/admin\/courses$/, "admin", (v) => admin.coursesView(v)],
  [/^#\/admin\/courses\/(\d+)$/, "admin", (v, m) => admin.courseDetailView(v, Number(m[1]))],
  [/^#\/admin\/import$/, "admin", (v) => admin.importView(v)],
  [/^#\/teacher\/courses$/, "teacher", (v) => teacher.coursesView(v)],
  [/^#\/teacher\/courses\/(\d+)$/, "teacher", (v, m) => teacher.courseDetailView(v, Number(m[1]))],
  [/^#\/teacher\/demo\/(\d+)$/, "teacher", (v, m) => teacher.demoCheckView(v, Number(m[1]))],
  [/^#\/student\/courses(?:\?status=(\w+))?$/, "student", (v, m) => student.coursesView(v, m[1] || "")],
  [/^#\/student\/courses\/(\d+)$/, "student", (v, m) => student.courseDetailView(v, Number(m[1]))],
  [/^#\/student\/submissions\/(\d+)$/, "student", (v, m) => student.submissionView(v, Number(m[1]))],
  [/^#\/student\/reports\/(\d+)$/, "student", (v, m) => student.reportView(v, Number(m[1]))],
];

function go(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

function renderTopbar() {
  const acc = accounts.active();
  const others = accounts.list().filter((a) => a.username !== acc?.username);
  $("#account").innerHTML = acc
    ? `<button class="notify-btn" id="notify-btn" title="站内消息">消息<span class="dot-count" id="unread" hidden></span></button>
       <div class="account-menu"><button class="account-btn">${badge(acc.role_label)} ${esc(acc.display_name)}<small>${esc(acc.username)}</small> ▾</button>
       <div class="account-pop">
         ${others
           .map((a) => `<button data-switch="${esc(a.username)}">${badge(a.role_label)} ${esc(a.display_name)} <small>${esc(a.username)}</small></button>`)
           .join("")}
         <button data-add>＋ 登录其他账号</button><button data-logout class="danger">退出当前账号</button>
       </div></div>`
    : "";
  $("#nav").innerHTML = acc
    ? NAV[acc.role].map(([href, label]) => `<a href="${href}" class="${location.hash.startsWith(href) ? "active" : ""}">${label}</a>`).join("")
    : "";
}

function loginView(view) {
  const saved = accounts.list();
  view.innerHTML = `<div class="login-wrap"><section class="card login-card">
    <h2>AI 舞蹈伴学 · 自测台</h2><p class="muted">管理员维护课程数据，讲师上传示范，学员完成练习并查看报告。</p>
    <form id="login-form" class="form">
      <label>登录名<input name="username" required autocomplete="username"></label>
      <label>密码<input name="password" type="password" required autocomplete="current-password"></label>
      <button class="btn primary block">登录</button>
    </form>
    ${saved.length ? `<h4>已登录账号（点击切换）</h4><div class="saved">${saved
      .map((a) => `<div class="saved-item"><button data-switch="${esc(a.username)}">${badge(a.role_label)} ${esc(a.display_name)} <small>${esc(a.username)}</small></button>
        <button class="icon-btn" data-forget="${esc(a.username)}" title="移除">✕</button></div>`)
      .join("")}</div>` : ""}
  </section></div>`;
  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const { username, password } = formData(e.target);
    try {
      const user = await login(username, password);
      toast(`欢迎，${user.display_name}`, "ok");
      go(HOME[user.role.code]);
    } catch (err) {
      showError(err);
    }
  });
}

function switchTo(username) {
  accounts.setActive(username);
  const acc = accounts.active();
  if (!acc) toast("登录已过期，请重新登录", "warn");
  go(acc ? HOME[acc.role] : "#/login");
}

async function refreshUnread() {
  const el = $("#unread");
  if (!el || !accounts.active()) return;
  try {
    const { unread } = await api.get("/api/v1/dance/notifications/unread-count");
    el.hidden = !unread;
    el.textContent = unread;
  } catch {
    el.hidden = true;
  }
}

function notificationTarget(n, role) {
  const [kind, id] = (n.link || "").split(":");
  if (kind === "report") return `#/student/reports/${id}`;
  if (kind === "submission") return `#/student/submissions/${id}`;
  if (kind === "demo_video" && role === "teacher") return `#/teacher/demo/${id}`;
  return null;
}

async function toggleNotifications() {
  const panel = $("#notify-panel");
  if (!panel.hidden) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  panel.innerHTML = `<div class="notify-head"><b>站内消息</b><button class="btn small" id="read-all">全部已读</button></div><div class="notify-list">加载中…</div>`;
  try {
    const list = await api.get("/api/v1/dance/notifications", { page_size: 30 });
    $(".notify-list", panel).innerHTML = list.length
      ? list
          .map((n) => `<button class="notify-item ${n.is_read ? "" : "unread"}" data-nid="${n.id}" data-link="${esc(n.link || "")}">
            <b>${esc(n.title)}</b><p>${esc(n.content)}</p><small>${esc(n.biz_type.label)} · ${esc(n.created_at)}</small></button>`)
          .join("")
      : emptyState("暂无消息");
  } catch (err) {
    showError(err);
  }
}

async function onNotificationClick(e) {
  const role = accounts.active()?.role;
  if (e.target.id === "read-all") {
    await api.patch("/api/v1/dance/notifications/read-all");
    $("#notify-panel").hidden = true;
    refreshUnread();
    return;
  }
  const item = e.target.closest("[data-nid]");
  if (!item) return;
  try {
    await api.patch(`/api/v1/dance/notifications/${item.dataset.nid}/read`);
  } catch (err) {
    showError(err);
  }
  $("#notify-panel").hidden = true;
  refreshUnread();
  const target = notificationTarget({ link: item.dataset.link }, role);
  if (target) location.hash = target;
}

async function route() {
  closeModal();
  $("#notify-panel").hidden = true;
  const view = freshView($("#view"));
  const acc = accounts.active();
  if (!acc) {
    renderTopbar();
    if (location.hash !== "#/login") history.replaceState(null, "", "#/login");
    loginView(view);
    return;
  }
  if (!location.hash || location.hash === "#/login" || location.hash === "#/") {
    history.replaceState(null, "", HOME[acc.role]);
  }
  renderTopbar();
  refreshUnread();
  const hit = ROUTES.find(([re]) => re.test(location.hash));
  if (!hit) {
    view.innerHTML = emptyState("页面不存在");
    return;
  }
  const [re, role, render] = hit;
  if (role !== acc.role) {
    view.innerHTML = `<div class="empty">当前账号为「${esc(acc.role_label)}」，该页面需要「${{ admin: "管理员", teacher: "讲师", student: "学员" }[role]}」账号，
      请在右上角切换账号。</div>`;
    return;
  }
  view.innerHTML = `<div class="loading">加载中…</div>`;
  try {
    await render(view, location.hash.match(re));
  } catch (err) {
    if (err.status === 401) {
      accounts.remove(acc.username);
      toast("登录已失效，请重新登录", "warn");
      go("#/login");
      return;
    }
    view.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
  }
}

document.addEventListener("click", (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.dataset.switch) switchTo(t.dataset.switch);
  else if (t.dataset.forget) {
    accounts.remove(t.dataset.forget);
    route();
  } else if (t.hasAttribute("data-add")) {
    accounts.clearActive();
    go("#/login");
  } else if (t.hasAttribute("data-logout")) {
    accounts.remove(accounts.activeName());
    go("#/login");
  } else if (t.id === "notify-btn") {
    toggleNotifications();
  }
});
$("#notify-panel").addEventListener("click", (e) => onNotificationClick(e).catch(showError));
window.addEventListener("hashchange", route);
setInterval(refreshUnread, 15000);
route();
