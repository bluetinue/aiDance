// 管理员区：用户、课程（封面 / 任务 / 学员）、JSON 批量导入
import { api } from "./api.js";
import { $, $all, badge, confirmDialog, emptyState, esc, fmtSec, formData, freshView, showError, toast } from "./ui.js";

const A = "/api/v1/dance/admin";

async function loadUsers(role) {
  return api.get(`${A}/users`, { role, page_size: 100 });
}

export async function usersView(view) {
  view.innerHTML = `<div class="page-head"><h2>用户管理</h2></div>
    <div class="grid-2">
      <section class="card"><h4>新建用户</h4>
        <form id="user-form" class="form">
          <label>登录名<input name="username" required pattern="[A-Za-z0-9_-]{3,50}" placeholder="字母数字下划线 3~50 位"></label>
          <label>展示名<input name="display_name" required maxlength="50"></label>
          <label>初始密码<input name="password" type="password" required minlength="8" placeholder="至少 8 位，含字母和数字" autocomplete="new-password"></label>
          <label>角色<select name="role"><option value="student">学员</option><option value="teacher">讲师</option><option value="admin">管理员</option></select></label>
          <button class="btn primary">创建</button>
        </form>
      </section>
      <section class="card"><div class="card-head"><h4>用户列表</h4>
        <select id="role-filter"><option value="">全部角色</option><option value="student">学员</option><option value="teacher">讲师</option><option value="admin">管理员</option></select></div>
        <div id="user-table"></div></section>
    </div>`;
  const render = async () => {
    const users = await loadUsers($("#role-filter").value);
    $("#user-table").innerHTML = users.length
      ? `<table class="table"><thead><tr><th>ID</th><th>登录名</th><th>展示名</th><th>角色</th><th>状态</th><th></th></tr></thead><tbody>${users
          .map(
            (u) => `<tr><td>${u.id}</td><td class="mono">${esc(u.username)}</td><td>${esc(u.display_name)}</td><td>${badge(u.role.label)}</td>
              <td>${u.is_active ? badge("启用", "ok") : badge("停用", "muted")}</td>
              <td class="actions"><button class="btn small" data-toggle="${u.id}" data-active="${u.is_active}">${u.is_active ? "停用" : "启用"}</button>
              <button class="btn small danger" data-del="${u.id}">删除</button></td></tr>`
          )
          .join("")}</tbody></table>`
      : emptyState("暂无用户");
  };
  $("#role-filter").addEventListener("change", () => render().catch(showError));
  $("#user-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api.post(`${A}/users`, formData(e.target));
      toast("用户已创建", "ok");
      e.target.reset();
      await render();
    } catch (err) {
      showError(err);
    }
  });
  $("#user-table").addEventListener("click", async (e) => {
    const t = e.target;
    try {
      if (t.dataset.toggle) {
        await api.patch(`${A}/users/${t.dataset.toggle}`, { is_active: t.dataset.active !== "true" });
        await render();
      } else if (t.dataset.del && (await confirmDialog("确认删除该用户？"))) {
        await api.del(`${A}/users/${t.dataset.del}`);
        toast("已删除", "ok");
        await render();
      }
    } catch (err) {
      showError(err);
    }
  });
  await render();
}

function teacherOptions(teachers, selected) {
  return `<option value="">未指定</option>${teachers
    .map((t) => `<option value="${t.id}" ${t.id === selected ? "selected" : ""}>${esc(t.display_name)}（${esc(t.username)}）</option>`)
    .join("")}`;
}

export async function coursesView(view) {
  const [courses, teachers] = await Promise.all([api.get(`${A}/courses`, { page_size: 100 }), loadUsers("teacher")]);
  view.innerHTML = `<div class="page-head"><h2>课程管理</h2></div>
    <div class="grid-2">
      <section class="card"><h4>新建课程</h4>
        <form id="course-form" class="form">
          <label>课程编码<input name="code" required pattern="[A-Za-z0-9_-]{2,32}" placeholder="如 C201"></label>
          <label>课程名称<input name="name" required maxlength="100"></label>
          <div class="row"><label>课程类型<input name="dance_type" required placeholder="拉丁舞"></label>
          <label>难度<input name="difficulty" required placeholder="入门"></label></div>
          <label>负责讲师<select name="teacher_id">${teacherOptions(teachers)}</select></label>
          <label>课程介绍<textarea name="description" rows="3" maxlength="5000"></textarea></label>
          <button class="btn primary">创建</button>
        </form>
      </section>
      <section class="card"><h4>课程列表</h4>${
        courses.length
          ? `<div class="course-list">${courses
              .map(
                (c) => `<a class="course-row" href="#/admin/courses/${c.id}">
                  <div class="cover sm" style="${c.cover_url ? `background-image:url('${esc(c.cover_url)}')` : ""}"></div>
                  <div><b>${esc(c.name)}</b><p class="muted">${esc(c.code)} · ${esc(c.dance_type)} · ${esc(c.difficulty)} · ${c.task_count} 个任务</p></div>
                  <span class="muted">${esc(c.teacher?.display_name || "未指定讲师")}</span></a>`
              )
              .join("")}</div>`
          : emptyState("暂无课程，可新建或使用批量导入")
      }</section>
    </div>`;
  $("#course-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = formData(e.target);
    body.teacher_id = body.teacher_id ? Number(body.teacher_id) : null;
    try {
      const c = await api.post(`${A}/courses`, body);
      toast("课程已创建", "ok");
      location.hash = `#/admin/courses/${c.id}`;
    } catch (err) {
      showError(err);
    }
  });
}

export async function courseDetailView(container, courseId) {
  const view = freshView(container);
  const [c, teachers, students] = await Promise.all([
    api.get(`${A}/courses/${courseId}`),
    loadUsers("teacher"),
    loadUsers("student"),
  ]);
  const memberIds = new Set(c.members.map((m) => m.id));
  const candidates = students.filter((s) => !memberIds.has(s.id));
  view.innerHTML = `<div class="page-head"><a href="#/admin/courses" class="back">‹ 课程管理</a><h2>${esc(c.name)} <small class="muted">${esc(c.code)}</small></h2>
      <button class="btn danger small" id="del-course">删除课程</button></div>
    <div class="grid-2">
      <section class="card"><h4>基础信息</h4>
        <form id="course-edit" class="form">
          <label>课程名称<input name="name" required value="${esc(c.name)}"></label>
          <div class="row"><label>课程类型<input name="dance_type" required value="${esc(c.dance_type)}"></label>
          <label>难度<input name="difficulty" required value="${esc(c.difficulty)}"></label></div>
          <label>负责讲师<select name="teacher_id">${teacherOptions(teachers, c.teacher?.id)}</select></label>
          <label>课程介绍<textarea name="description" rows="3">${esc(c.description)}</textarea></label>
          <button class="btn primary">保存</button>
        </form>
        <h4>课程封面</h4>
        <div class="cover-edit"><div class="cover" style="${c.cover_url ? `background-image:url('${esc(c.cover_url)}')` : ""}">${c.cover_url ? "" : "暂无封面"}</div>
          <label class="btn">选择图片<input type="file" id="cover-file" accept="image/jpeg,image/png,image/webp" hidden></label></div>
      </section>
      <section class="card"><h4>参与学员（${c.members.length}）</h4>
        <div class="chips">${c.members
          .map((m) => `<span class="chip">${esc(m.display_name)}<button data-remove="${m.id}" title="移除">✕</button></span>`)
          .join("") || '<span class="muted">暂无学员</span>'}</div>
        <form id="member-form" class="form inline">
          <select name="student" multiple size="4">${candidates
            .map((s) => `<option value="${s.id}">${esc(s.display_name)}（${esc(s.username)}）</option>`)
            .join("")}</select>
          <button class="btn" ${candidates.length ? "" : "disabled"}>添加所选学员</button>
        </form>
      </section>
    </div>
    <section class="card"><h4>学习任务（${c.tasks.length}）</h4>
      <table class="table"><thead><tr><th>序号</th><th>任务名称</th><th>类型</th><th>难度</th><th>示范时长</th><th>示范</th><th>任务要求</th><th></th></tr></thead><tbody>
      ${c.tasks
        .map(
          (t) => `<tr><td>${t.seq}</td><td>${esc(t.name)}</td><td>${esc(t.task_type)}</td><td>${esc(t.difficulty)}</td><td>${fmtSec(t.demo_duration_sec)}</td>
            <td>${t.has_demo ? badge("已上传") : badge("待上传")}</td><td class="clip">${esc(t.requirement)}</td>
            <td><button class="btn small danger" data-del-task="${t.id}">删除</button></td></tr>`
        )
        .join("") || `<tr><td colspan="8">${emptyState("暂无任务")}</td></tr>`}</tbody></table>
      <form id="task-form" class="form grid-task">
        <input name="name" required placeholder="任务名称">
        <input name="task_type" required placeholder="任务类型，如 基础动作">
        <input name="difficulty" required placeholder="难度">
        <input name="demo_duration_sec" type="number" min="1" max="600" step="1" required placeholder="示范时长（秒）">
        <input name="requirement" placeholder="任务要求">
        <button class="btn primary">新增任务</button>
      </form>
    </section>`;

  const reload = () => courseDetailView(view, courseId).catch(showError);
  $("#course-edit").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = formData(e.target);
    body.teacher_id = body.teacher_id ? Number(body.teacher_id) : null;
    try {
      await api.put(`${A}/courses/${courseId}`, body);
      toast("已保存", "ok");
      reload();
    } catch (err) {
      showError(err);
    }
  });
  $("#cover-file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      await api.upload(`${A}/courses/${courseId}/cover`, { file: [file, file.name] }, "PUT");
      toast("封面已更新", "ok");
      reload();
    } catch (err) {
      showError(err);
    }
  });
  $("#member-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ids = $all("option:checked", e.target).map((o) => Number(o.value));
    if (!ids.length) return toast("请先选择学员", "warn");
    try {
      await api.post(`${A}/courses/${courseId}/members`, { student_ids: ids });
      reload();
    } catch (err) {
      showError(err);
    }
  });
  $("#task-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = formData(e.target);
    body.demo_duration_sec = Number(body.demo_duration_sec);
    try {
      await api.post(`${A}/courses/${courseId}/tasks`, body);
      toast("任务已新增", "ok");
      reload();
    } catch (err) {
      showError(err);
    }
  });
  view.addEventListener("click", async (e) => {
    const t = e.target;
    try {
      if (t.dataset.remove && (await confirmDialog("确认移除该学员？"))) {
        await api.del(`${A}/courses/${courseId}/members/${t.dataset.remove}`);
        reload();
      } else if (t.dataset.delTask && (await confirmDialog("确认删除该任务？相关示范与练习记录将一并删除"))) {
        await api.del(`${A}/tasks/${t.dataset.delTask}`);
        reload();
      } else if (t.id === "del-course" && (await confirmDialog("确认删除该课程？"))) {
        await api.del(`${A}/courses/${courseId}`);
        toast("课程已删除", "ok");
        location.hash = "#/admin/courses";
      }
    } catch (err) {
      showError(err);
    }
  });
}

const IMPORT_SAMPLE = {
  users: [
    { username: "teacher_demo", display_name: "示例讲师", password: "ChangeMe2026", role: "teacher" },
    { username: "student_demo", display_name: "示例学员", password: "ChangeMe2026", role: "student" },
  ],
  courses: [
    {
      code: "C201",
      name: "爵士舞入门",
      dance_type: "爵士舞",
      difficulty: "入门",
      description: "爵士舞基础律动与组合",
      teacher_username: "teacher_demo",
      student_usernames: ["student_demo"],
      tasks: [
        { seq: 1, name: "基础律动", task_type: "基础动作", difficulty: "入门", requirement: "跟随节拍完成律动", demo_duration_sec: 45 },
        { seq: 2, name: "8 拍组合", task_type: "组合练习", difficulty: "入门", requirement: "完整完成 8 拍组合", demo_duration_sec: 60 },
      ],
    },
  ],
};

export async function importView(view) {
  view.innerHTML = `<div class="page-head"><h2>批量导入</h2></div>
    <section class="card">
      <p class="muted">按 JSON 一次导入用户、课程、任务与参与学员（单事务）。已存在的登录名跳过；课程按编码更新、任务按序号更新。示例中的密码仅为占位，导入前请修改。</p>
      <div class="toolbar"><button class="btn" id="fill-sample">填入示例</button>
        <label class="btn">从文件读取<input type="file" id="import-file" accept="application/json,.json" hidden></label></div>
      <textarea id="import-json" class="code" rows="18" spellcheck="false"></textarea>
      <div class="toolbar"><button class="btn primary" id="do-import">导入</button><span id="import-result" class="muted"></span></div>
    </section>`;
  $("#fill-sample").addEventListener("click", () => {
    $("#import-json").value = JSON.stringify(IMPORT_SAMPLE, null, 2);
  });
  $("#import-file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (file) $("#import-json").value = await file.text();
  });
  $("#do-import").addEventListener("click", async () => {
    let body;
    try {
      body = JSON.parse($("#import-json").value);
    } catch {
      return toast("JSON 格式不正确", "error");
    }
    try {
      const r = await api.post(`${A}/imports`, body);
      $("#import-result").textContent = `新增用户 ${r.users_created}（跳过 ${r.users_skipped}），新增课程 ${r.courses_created}、更新 ${r.courses_updated}，新增任务 ${r.tasks_created}、更新 ${r.tasks_updated}，添加学员 ${r.members_added}`;
      toast("导入成功", "ok");
    } catch (err) {
      showError(err);
    }
  });
}
