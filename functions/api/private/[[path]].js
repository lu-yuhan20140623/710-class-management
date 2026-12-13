// Cloudflare Pages Function：私有部署（用户名 + 提取码）
//
// 隐私设计：
// - 安装包只存在 Workers KV 里，仓库和网站静态目录中都没有副本，猜不到任何真实路径；
// - 验证通过才下发短时票据，下载链接里只有随机票据和文件 id，不含存储键；
// - 用户名/提取码任何一项错误都返回同一句提示，不暴露账号是否存在；
// - 同一 IP 连续失败会被短暂限流；所有响应都是 no-store，不缓存。
//
// 存储：KV 绑定 PRIVATE（未配置时回退 BUGS），键空间：
//   priv:config         { users:[{name,code,enabled,note}], files:[{id,name,version,size,sha256,note,createdAt,members}] }
//   priv:blob:<id>      安装包二进制
//   priv:ticket:<token> 票据 { user, exp }（TTL 300s）
//   priv:fail:<ip>      失败计数（TTL 600s）
//
// 公共接口：
//   POST /api/private/login              {username, code} → 文件列表 + 票据
//   GET  /api/private/download?ticket=&id= 凭票据下载
// 管理接口（请求头 x-admin-token，值取 PRIVATE_ADMIN_TOKEN，未配置时用 BUG_ADMIN_TOKEN）：
//   GET  /api/private/admin/list
//   POST /api/private/admin/config       {users?:[], files?:[]}（缺省字段保持不变）
//   POST /api/private/admin/upload?name=&version=&note=   请求体为文件二进制
//   DELETE /api/private/admin/file/<id>

const TICKET_TTL = 300;
const FAIL_WINDOW = 600;
const FAIL_LIMIT = 10;
const MAX_BYTES = 25 * 1024 * 1024;   // KV 单值上限

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-robots-tag": "noindex, nofollow",
    },
  });
}

function kvOf(env) {
  return env.PRIVATE || env.BUGS || null;
}

function normCode(value) {
  return String(value || "").replace(/\s+/g, "");
}

function normName(value) {
  return String(value || "").trim();
}

function tokenOf(request) {
  const header = request.headers.get("x-admin-token") || "";
  const bearer = (request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  return normCode(header) || normCode(bearer);
}

function requireAdmin(request, env) {
  const expected = normCode(env.PRIVATE_ADMIN_TOKEN) || normCode(env.BUG_ADMIN_TOKEN);
  if (!expected) return { error: json({ ok: false, error: "未配置管理密钥" }, 503) };
  if (tokenOf(request) !== expected) return { error: json({ ok: false, error: "未授权" }, 401) };
  return {};
}

async function readJson(request) {
  try {
    return await request.json();
  } catch {
    return null;
  }
}

async function loadConfig(kv) {
  const cfg = await kv.get("priv:config", { type: "json" });
  const users = Array.isArray(cfg && cfg.users) ? cfg.users : [];
  const files = Array.isArray(cfg && cfg.files) ? cfg.files : [];
  return { users, files };
}

async function saveConfig(kv, cfg) {
  await kv.put("priv:config", JSON.stringify(cfg));
}

function publicFile(item) {
  return {
    id: item.id,
    name: item.name || "安装包",
    version: item.version || "",
    size: Number(item.size || 0),
    sha256: item.sha256 || "",
    note: item.note || "",
    createdAt: item.createdAt || 0,
  };
}

function visible(item, username) {
  const members = Array.isArray(item.members) ? item.members : [];
  if (!members.length) return true;
  return members.some((m) => normName(m).toLowerCase() === username.toLowerCase());
}

// ---------- 登录 ----------
async function failCount(kv, ip) {
  const n = await kv.get(`priv:fail:${ip}`, { type: "text" });
  return Number(n || 0);
}

async function bumpFail(kv, ip) {
  const n = (await failCount(kv, ip)) + 1;
  await kv.put(`priv:fail:${ip}`, String(n), { expirationTtl: FAIL_WINDOW });
}

async function login(request, env, kv) {
  const body = (await readJson(request)) || {};
  const username = normName(body.username);
  const code = normCode(body.code);
  if (!username || !code) return json({ ok: false, error: "请填写用户名和提取码" });

  const ip = request.headers.get("cf-connecting-ip") || "unknown";
  if ((await failCount(kv, ip)) >= FAIL_LIMIT) {
    return json({ ok: false, error: "尝试次数过多，请稍后再试" }, 429);
  }

  const cfg = await loadConfig(kv);
  const user = cfg.users.find(
    (u) =>
      u &&
      u.enabled !== false &&
      normName(u.name).toLowerCase() === username.toLowerCase() &&
      normCode(u.code) === code
  );
  if (!user) {
    await bumpFail(kv, ip);
    return json({ ok: false, error: "用户名或提取码不正确" });
  }
  await kv.delete(`priv:fail:${ip}`);

  const files = cfg.files.filter((f) => f && f.id && visible(f, username)).map(publicFile);
  const ticket = crypto.randomUUID().replace(/-/g, "");
  await kv.put(`priv:ticket:${ticket}`, JSON.stringify({
    user: normName(user.name),
    exp: Date.now() + TICKET_TTL * 1000,
  }), { expirationTtl: TICKET_TTL });

  return json({ ok: true, user: normName(user.name), expiresIn: TICKET_TTL, files, ticket });
}

// ---------- 下载 ----------
function asciiName(name) {
  const cleaned = String(name || "setup.exe").replace(/[^\x20-\x7e]/g, "_").replace(/["\\]/g, "_");
  return cleaned || "setup.exe";
}

async function download(request, env, kv) {
  const url = new URL(request.url);
  const ticket = normCode(url.searchParams.get("ticket"));
  const id = normName(url.searchParams.get("id"));
  if (!ticket || !id) return json({ ok: false, error: "缺少参数" }, 400);

  const session = await kv.get(`priv:ticket:${ticket}`, { type: "json" });
  if (!session || Number(session.exp || 0) < Date.now()) {
    return json({ ok: false, error: "验证已过期，请重新输入用户名和提取码" }, 403);
  }

  const cfg = await loadConfig(kv);
  const item = cfg.files.find((f) => f && f.id === id && visible(f, String(session.user || "")));
  if (!item) return json({ ok: false, error: "文件不存在或无权下载" }, 404);

  const blob = await kv.get(`priv:blob:${id}`, { type: "arrayBuffer" });
  if (!blob) return json({ ok: false, error: "文件暂不可用，请联系管理员" }, 404);

  return new Response(blob, {
    headers: {
      "content-type": "application/octet-stream",
      "content-length": String(blob.byteLength),
      "content-disposition": `attachment; filename="${asciiName(item.name)}"; ` +
        `filename*=UTF-8''${encodeURIComponent(item.name || "setup.exe")}`,
      "cache-control": "no-store",
      "x-robots-tag": "noindex, nofollow",
    },
  });
}

// ---------- 管理 ----------
async function listConfig(request, env, kv) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  const cfg = await loadConfig(kv);
  return json({ ok: true, count: cfg.files.length, users: cfg.users.length, ...cfg });
}

async function setConfig(request, env, kv) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  const body = await readJson(request);
  if (!body) return json({ ok: false, error: "请求体不是合法 JSON" });
  const cfg = await loadConfig(kv);

  if (Array.isArray(body.users)) {
    const users = [];
    for (const raw of body.users) {
      if (!raw) continue;
      const name = normName(raw.name);
      const code = normCode(raw.code);
      if (!name || !code) return json({ ok: false, error: "每个用户都要有用户名和提取码" });
      users.push({
        name,
        code,
        enabled: raw.enabled !== false,
        note: String(raw.note || "").slice(0, 100),
      });
    }
    cfg.users = users;
  }
  if (Array.isArray(body.files)) {
    cfg.files = body.files
      .filter((f) => f && f.id)
      .map((f) => ({
        id: String(f.id),
        name: String(f.name || "安装包").slice(0, 120),
        version: String(f.version || "").slice(0, 20),
        size: Number(f.size || 0),
        sha256: String(f.sha256 || ""),
        note: String(f.note || "").slice(0, 200),
        createdAt: Number(f.createdAt || Date.now()),
        members: Array.isArray(f.members) ? f.members.map((m) => normName(m)).filter(Boolean) : [],
      }));
  }
  await saveConfig(kv, cfg);
  return json({ ok: true, users: cfg.users.length, files: cfg.files.length });
}

async function adminUpload(request, env, kv) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;

  const buf = await request.arrayBuffer();
  if (!buf || buf.byteLength < 1024) return json({ ok: false, error: "请把安装包二进制放在请求体里" });
  if (buf.byteLength > MAX_BYTES) {
    return json({ ok: false, error: "文件超过 25 MB，KV 放不下，请换 R2 方案" }, 413);
  }

  const url = new URL(request.url);
  const name = String(url.searchParams.get("name") || "setup.exe")
    .replace(/^.*[\\/]/, "")
    .slice(0, 120) || "setup.exe";
  const version = String(url.searchParams.get("version") || "").slice(0, 20);
  const note = String(url.searchParams.get("note") || "").slice(0, 200);
  const members = String(url.searchParams.get("members") || "")
    .split(",").map((m) => normName(m)).filter(Boolean);

  // 大文件在 Pages Functions 免费额度下算 SHA256 容易超 CPU 配额，
  // 优先用调用方算好传过来的值；没传且文件不大时才自己算。
  let sha256 = String(url.searchParams.get("sha256") || "").toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(sha256)) {
    sha256 = "";
    if (buf.byteLength <= 4 * 1024 * 1024) {
      const digest = await crypto.subtle.digest("SHA-256", buf);
      sha256 = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
    }
  }
  const id = crypto.randomUUID().replace(/-/g, "").slice(0, 16);

  const cfg = await loadConfig(kv);
  // 同名同版本的旧包直接替换，避免越堆越多
  const old = cfg.files.filter((f) => f.name === name && f.version === version);
  cfg.files = cfg.files.filter((f) => !(f.name === name && f.version === version));
  for (const item of old) await kv.delete(`priv:blob:${item.id}`);

  await kv.put(`priv:blob:${id}`, buf);
  cfg.files.unshift({
    id, name, version, size: buf.byteLength, sha256, note,
    createdAt: Date.now(), members,
  });
  await saveConfig(kv, cfg);

  return json({ ok: true, id, name, version, size: buf.byteLength, sha256 });
}

async function removeFile(request, env, kv, id) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  const cfg = await loadConfig(kv);
  const target = cfg.files.find((f) => f.id === id);
  cfg.files = cfg.files.filter((f) => f.id !== id);
  await saveConfig(kv, cfg);
  if (target) await kv.delete(`priv:blob:${id}`);
  return json({ ok: true, id, deleted: !!target });
}

export async function onRequest(context) {
  const { request, env, params } = context;
  const kv = kvOf(env);
  if (!kv) return json({ ok: false, error: "私有部署存储未配置（缺少 PRIVATE / BUGS 绑定）" }, 503);

  const seg = Array.isArray(params.path) ? params.path : params.path ? [params.path] : [];
  const method = request.method.toUpperCase();

  if (seg.length === 1 && seg[0] === "login" && method === "POST") return login(request, env, kv);
  if (seg.length === 1 && seg[0] === "download" && method === "GET") return download(request, env, kv);

  if (seg[0] === "admin") {
    if (seg.length === 2 && seg[1] === "upload" && method === "POST") return adminUpload(request, env, kv);
    if (seg.length === 2 && seg[1] === "config" && method === "POST") return setConfig(request, env, kv);
    if (seg.length === 2 && seg[1] === "list" && method === "GET") return listConfig(request, env, kv);
    if (seg.length === 3 && seg[1] === "file" && method === "DELETE") return removeFile(request, env, kv, seg[2]);
  }

  return json({ ok: false, error: "接口不存在" }, 404);
}
