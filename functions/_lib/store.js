// 官网共享后端工具：D1 键值存储、JSON 响应、限流、口令散列、会话、实名/手机号校验
// 说明：站点与云同步后端共用同一个 D1 绑定 RELAY_DB，键名按业务前缀隔离：
//   sug/<id>            产品建议
//   dev/acct/<id>       开发者账号
//   dev/phone/<phone>   手机号 → 账号 id
//   dev/sess/<hash>     登录会话
//   dev/otp/<phone>     短信验证码
//   dev/plugin/<id>     第三方插件投稿
//   rl/<scope>/<ip>     限流计数

export const JSON_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
};

export const SESSION_COOKIE = "dv_session";
export const SESSION_TTL_MS = 7 * 24 * 60 * 60 * 1000;

// 插件可选应用端（安卓三端在上架时会同时映射为 android，兼容现有客户端）
export const PLATFORMS = [
  { id: "windows", label: "电脑端（Windows）" },
  { id: "android_teacher", label: "安卓教师端" },
  { id: "android_parent", label: "安卓家长端" },
  { id: "android_device", label: "安卓一体机" },
  { id: "web", label: "网页端" },
];

export const LICENSES = [
  "MIT",
  "Apache-2.0",
  "GPL-3.0",
  "LGPL-3.0",
  "AGPL-3.0",
  "MPL-2.0",
  "BSD-3-Clause",
  "BSD-2-Clause",
  "Unlicense",
  "CC0-1.0",
];

export const CATEGORIES = ["课堂", "课表", "工具", "数据", "其他"];

// 产品建议
export const SUGGEST_STATUSES = ["pending", "planned", "adopted", "rejected"];
export const SUGGEST_CATEGORIES = ["功能建议", "体验优化", "内容资源", "其他"];
export const SUGGEST_SIDES = ["电脑端", "网页版", "手机端", "插件"];

export function json(body, status = 200, headers = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...JSON_HEADERS, ...headers },
  });
}

export function fail(error, status = 400) {
  return json({ ok: false, error }, status);
}

export async function readJson(request) {
  try {
    const data = await request.json();
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;
  }
}

// ---------------- D1 存储 ----------------
let schemaReady = null;

export async function ready(env) {
  if (!env || !env.RELAY_DB) throw new Error("未配置 RELAY_DB 绑定");
  if (!schemaReady) {
    schemaReady = env.RELAY_DB
      .prepare("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
      .run()
      .catch((err) => {
        schemaReady = null;
        throw err;
      });
  }
  await schemaReady;
  return env.RELAY_DB;
}

export async function dbGet(env, key) {
  const db = await ready(env);
  const row = await db.prepare("SELECT v FROM kv WHERE k = ?").bind(key).first();
  if (!row || typeof row.v !== "string") return null;
  try {
    return JSON.parse(row.v);
  } catch {
    return null;
  }
}

export async function dbSet(env, key, value) {
  const db = await ready(env);
  await db
    .prepare("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v")
    .bind(key, JSON.stringify(value))
    .run();
}

export async function dbDelete(env, key) {
  const db = await ready(env);
  await db.prepare("DELETE FROM kv WHERE k = ?").bind(key).run();
}

export async function dbList(env, prefix) {
  const db = await ready(env);
  const res = await db
    .prepare("SELECT k FROM kv WHERE k LIKE ? ORDER BY k")
    .bind(prefix + "%")
    .all();
  return (res.results || []).map((row) => row.k);
}

// ---------------- 基础工具 ----------------
const encoder = new TextEncoder();

export function clientIp(request) {
  return (
    request.headers.get("cf-connecting-ip") ||
    (request.headers.get("x-forwarded-for") || "").split(",")[0].trim() ||
    "0.0.0.0"
  );
}

export function sameOrigin(request) {
  const origin = request.headers.get("origin");
  if (!origin) return true; // 命令行/服务端调用没有 Origin，交给后续鉴权
  try {
    return new URL(origin).host === new URL(request.url).host;
  } catch {
    return false;
  }
}

function hexOf(buf) {
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function sha256Hex(text) {
  return hexOf(await crypto.subtle.digest("SHA-256", encoder.encode(String(text))));
}

export function b64encode(buf) {
  const bytes = new Uint8Array(buf);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

export function b64decode(text) {
  const binary = atob(String(text));
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}

export function randomToken(bytes = 32) {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return b64encode(arr).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function newSalt() {
  const arr = new Uint8Array(16);
  crypto.getRandomValues(arr);
  return b64encode(arr);
}

// PBKDF2-SHA256；迭代次数兼顾 Cloudflare 免费版 CPU 限制
export async function hashPassword(password, saltB64) {
  const key = await crypto.subtle.importKey(
    "raw", encoder.encode(String(password)), "PBKDF2", false, ["deriveBits"]
  );
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", salt: b64decode(saltB64), iterations: 60000, hash: "SHA-256" },
    key,
    256
  );
  return b64encode(bits);
}

export function safeEqual(a, b) {
  const left = String(a == null ? "" : a);
  const right = String(b == null ? "" : b);
  if (left.length !== right.length) return false;
  let diff = 0;
  for (let i = 0; i < left.length; i += 1) diff |= left.charCodeAt(i) ^ right.charCodeAt(i);
  return diff === 0;
}

export function normalizePhone(value) {
  return String(value || "").replace(/[^\d]/g, "").slice(0, 11);
}

export function validPhone(phone) {
  return /^1[3-9]\d{9}$/.test(String(phone || ""));
}

export function maskPhone(phone) {
  const s = String(phone || "");
  return s.length === 11 ? `${s.slice(0, 3)}****${s.slice(7)}` : s;
}

// 18 位居民身份证号（含校验位）
export function validIdCard(value) {
  const id = String(value || "").trim().toUpperCase();
  if (!/^\d{17}[\dX]$/.test(id)) return false;
  const weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2];
  const codes = "10X98765432";
  let sum = 0;
  for (let i = 0; i < 17; i += 1) sum += Number(id[i]) * weights[i];
  return codes[sum % 11] === id[17];
}

export function isSemver(value) {
  return /^\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(String(value || "").trim());
}

export function isHttpsUrl(value) {
  const text = String(value || "").trim();
  if (!/^https:\/\/[^\s]+$/i.test(text)) return false;
  try {
    const url = new URL(text);
    return !!url.hostname;
  } catch {
    return false;
  }
}

// ---------------- 限流 ----------------
export async function rateLimit(env, request, scope, limit, windowMs) {
  const key = `rl/${scope}/${clientIp(request)}`;
  const now = Date.now();
  const rec = await dbGet(env, key);
  if (!rec || !rec.resetAt || rec.resetAt <= now) {
    await dbSet(env, key, { count: 1, resetAt: now + windowMs });
    return { ok: true, remaining: Math.max(0, limit - 1) };
  }
  if ((rec.count || 0) >= limit) {
    return { ok: false, retryAfter: Math.max(1, Math.ceil((rec.resetAt - now) / 1000)) };
  }
  await dbSet(env, key, { count: (rec.count || 0) + 1, resetAt: rec.resetAt });
  return { ok: true, remaining: Math.max(0, limit - rec.count - 1) };
}

// ---------------- 会话（httpOnly Cookie） ----------------
export function parseCookies(request) {
  const raw = request.headers.get("cookie") || "";
  const out = {};
  raw.split(";").forEach((part) => {
    const idx = part.indexOf("=");
    if (idx < 0) return;
    out[part.slice(0, idx).trim()] = part.slice(idx + 1).trim();
  });
  return out;
}

export function sessionCookie(token, request, maxAgeSeconds = Math.floor(SESSION_TTL_MS / 1000)) {
  const secure = new URL(request.url).protocol === "https:" ? "; Secure" : "";
  return `${SESSION_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${maxAgeSeconds}${secure}`;
}

export function clearSessionCookie() {
  return `${SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0`;
}

export async function createSession(env, accountId, request) {
  const token = randomToken(32);
  const hash = await sha256Hex(token);
  const now = Date.now();
  await dbSet(env, `dev/sess/${hash}`, {
    accountId,
    createdAt: now,
    expiresAt: now + SESSION_TTL_MS,
    ip: clientIp(request),
    ua: String(request.headers.get("user-agent") || "").slice(0, 200),
  });
  return { token, hash, maxAge: Math.floor(SESSION_TTL_MS / 1000) };
}

export async function getSession(request, env) {
  const token = parseCookies(request)[SESSION_COOKIE] || "";
  if (!token) return null;
  const hash = await sha256Hex(token);
  const record = await dbGet(env, `dev/sess/${hash}`);
  if (!record) return null;
  if (!record.expiresAt || record.expiresAt <= Date.now()) {
    await dbDelete(env, `dev/sess/${hash}`);
    return null;
  }
  const account = await dbGet(env, `dev/acct/${record.accountId}`);
  if (!account) return null;
  return { token, hash, record, account };
}

export async function destroySession(request, env) {
  const token = parseCookies(request)[SESSION_COOKIE] || "";
  if (token) await dbDelete(env, `dev/sess/${await sha256Hex(token)}`);
}

export async function destroyAccountSessions(env, accountId) {
  const keys = await dbList(env, "dev/sess/");
  for (const key of keys) {
    const rec = await dbGet(env, key);
    if (rec && rec.accountId === accountId) await dbDelete(env, key);
  }
}

// ---------------- 管理密钥 ----------------
export function adminTokenOf(env) {
  return String(env.PLUGIN_ADMIN_TOKEN || env.BUG_ADMIN_TOKEN || "");
}

export function requireAdmin(request, env) {
  const token = adminTokenOf(env);
  if (!token) {
    return { error: fail("未配置管理密钥（PLUGIN_ADMIN_TOKEN / BUG_ADMIN_TOKEN）", 503) };
  }
  const header = (request.headers.get("x-admin-token") || "").trim();
  const bearer = (request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "").trim();
  if (!safeEqual(header, token) && !safeEqual(bearer, token)) {
    return { error: fail("未授权", 401) };
  }
  return {};
}

// ---------------- 上架映射 ----------------
// 把投稿记录转换成插件市场清单条目（与官网 plugins/market.json 字段保持一致）
export function toMarketItem(plugin) {
  const platforms = Array.isArray(plugin.platforms) ? plugin.platforms.slice() : [];
  if (platforms.some((p) => p.startsWith("android_")) && !platforms.includes("android")) {
    platforms.push("android");
  }
  return {
    id: plugin.slug,
    name: plugin.name,
    version: plugin.version,
    api_version: Number(plugin.api_version) || 1,
    description: plugin.summary,
    detail: plugin.description || "",
    author: plugin.ownerNickname || "第三方开发者",
    category: plugin.category || "其他",
    tags: Array.isArray(plugin.tags) ? plugin.tags : [],
    requires: [],
    homepage: plugin.homepage || "",
    open_source: plugin.open_source ? plugin.repo_url || "" : "",
    license: plugin.open_source ? plugin.license || "" : "",
    open: !!plugin.open_source,
    platforms,
    min_app_version: plugin.min_app_version,
    package: plugin.download_url,
    sha256: plugin.sha256,
    size: Number(plugin.size) || 0,
    artifact: "",
    third_party: true,
    updated_at: plugin.approvedAt || plugin.updatedAt || plugin.createdAt || 0,
  };
}
