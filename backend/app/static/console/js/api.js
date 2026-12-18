// 接口封装与本地账号（仅保存 token，不保存密码）
const ACCOUNTS_KEY = "dance_console_accounts";
const ACTIVE_KEY = "dance_console_active";

export class ApiError extends Error {
  constructor(message, code, status, data) {
    super(message);
    this.code = code;
    this.status = status;
    this.data = data;
  }
}

export const accounts = {
  list() {
    try {
      return JSON.parse(localStorage.getItem(ACCOUNTS_KEY) || "[]");
    } catch {
      return [];
    }
  },
  save(list) {
    localStorage.setItem(ACCOUNTS_KEY, JSON.stringify(list));
  },
  upsert(entry) {
    const list = this.list().filter((a) => a.username !== entry.username);
    list.unshift(entry);
    this.save(list);
    this.setActive(entry.username);
  },
  remove(username) {
    this.save(this.list().filter((a) => a.username !== username));
    if (this.activeName() === username) localStorage.removeItem(ACTIVE_KEY);
  },
  activeName() {
    return localStorage.getItem(ACTIVE_KEY);
  },
  setActive(username) {
    localStorage.setItem(ACTIVE_KEY, username);
  },
  clearActive() {
    localStorage.removeItem(ACTIVE_KEY);
  },
  active() {
    const name = this.activeName();
    const acc = this.list().find((a) => a.username === name);
    if (!acc) return null;
    if (acc.expires_at && acc.expires_at < Date.now()) return null;
    return acc;
  },
};

async function request(method, path, { body, form, query } = {}) {
  const url = new URL(path, location.origin);
  if (query) {
    Object.entries(query).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, v);
    });
  }
  const headers = {};
  const acc = accounts.active();
  if (acc) headers.Authorization = `Bearer ${acc.token}`;
  let payload;
  if (form) {
    payload = form;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let resp;
  try {
    resp = await fetch(url, { method, headers, body: payload });
  } catch (err) {
    throw new ApiError("网络中断，请检查服务是否启动", 0, 0);
  }
  let json = null;
  try {
    json = await resp.json();
  } catch {
    json = null;
  }
  if (!resp.ok || (json && typeof json.code === "number" && json.code >= 40000)) {
    let message = (json && (json.message || json.detail)) || `请求失败（HTTP ${resp.status}）`;
    if (Array.isArray(json?.data) && json.data[0]?.msg) {
      const first = json.data[0];
      message = `${message}：${first.loc.replace(/^body\./, "")} ${first.msg}`;
    }
    throw new ApiError(message, json?.code ?? resp.status, resp.status, json?.data);
  }
  return json ? json.data : null;
}

export const api = {
  get: (path, query) => request("GET", path, { query }),
  post: (path, body) => request("POST", path, { body }),
  put: (path, body) => request("PUT", path, { body }),
  patch: (path, body) => request("PATCH", path, { body }),
  del: (path) => request("DELETE", path),
  upload: (path, fields, method = "POST") => {
    const form = new FormData();
    Object.entries(fields).forEach(([k, v]) => {
      if (v === undefined || v === null) return;
      if (Array.isArray(v)) form.append(k, v[0], v[1]);
      else form.append(k, v);
    });
    return request(method, path, { form });
  },
};

export async function login(username, password) {
  const data = await api.post("/api/v1/dance/auth/login", { username, password });
  accounts.upsert({
    username: data.user.username,
    display_name: data.user.display_name,
    role: data.user.role.code,
    role_label: data.user.role.label,
    token: data.access_token,
    expires_at: Date.now() + data.expires_in * 1000,
  });
  return data.user;
}
