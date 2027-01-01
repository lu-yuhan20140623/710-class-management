// Cloudflare Pages Function：云同步中继 API（D1 存储）
// 路径与参数与旧 Netlify 后端完全一致，电脑端 / 手机端无需改动。
//
// 存储：D1 绑定 RELAY_DB，单表 kv(k, v)，v 为 JSON 文本；键名沿用
//   dev/<id>、pc/<id>/meta、req/<phoneId>/<requestId>、snap/<pcId>/<phoneId>、act/<pcId>/<actionId>
// 服务端只存“密文 + 公钥”，快照与指令的明文不离开两端。
const PAIR_TTL_MS = 10 * 60 * 1000;
// 3.0.0：教师加入班级、申请改科目都由班主任审批，有效期延长到 1 小时
const TEACHER_TTL_MS = 60 * 60 * 1000;
const MAX_ACTIONS = 20;
const CLASS_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

const JSON_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
};

function json(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: JSON_HEADERS });
}

function fail(message, status = 400) {
  return json({ ok: false, error: message }, status);
}

// 快照内容哈希：客户端带 since/etag 时用于判断“数据没变”，避免重复下发整份密文
async function etagOf(text) {
  const buf = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode(String(text))
  );
  return [...new Uint8Array(buf)].slice(0, 8)
    .map((b) => b.toString(16).padStart(2, "0")).join("");
}

// ---------------- 存储（D1） ----------------
let schemaReady = null;

function ready(env) {
  if (!env.RELAY_DB) throw new Error("未配置 RELAY_DB 绑定");
  if (!schemaReady) {
    schemaReady = env.RELAY_DB
      .prepare("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
      .run()
      .catch((err) => {
        schemaReady = null;
        throw err;
      });
  }
  return schemaReady.then(() => env.RELAY_DB);
}

async function dbGet(env, key) {
  const db = await ready(env);
  const row = await db.prepare("SELECT v FROM kv WHERE k = ?").bind(key).first();
  if (!row || typeof row.v !== "string") return null;
  try {
    return JSON.parse(row.v);
  } catch {
    return null;
  }
}

async function dbSet(env, key, value) {
  const db = await ready(env);
  await db
    .prepare("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v")
    .bind(key, JSON.stringify(value))
    .run();
}

async function dbDelete(env, key) {
  const db = await ready(env);
  await db.prepare("DELETE FROM kv WHERE k = ?").bind(key).run();
}

async function dbList(env, prefix) {
  const db = await ready(env);
  const res = await db
    .prepare("SELECT k FROM kv WHERE k LIKE ? ORDER BY k")
    .bind(prefix + "%")
    .all();
  return (res.results || []).map((row) => row.k);
}

// ---------------- 鉴权 ----------------
function bearer(request) {
  const raw = request.headers.get("authorization") || "";
  return raw.toLowerCase().startsWith("bearer ") ? raw.slice(7).trim() : "";
}

async function hashSecret(secret) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(secret)));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function newSecret() {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

function safeEqual(a, b) {
  const left = String(a);
  const right = String(b);
  if (left.length !== right.length) return false;
  let diff = 0;
  for (let i = 0; i < left.length; i += 1) {
    diff |= left.charCodeAt(i) ^ right.charCodeAt(i);
  }
  return diff === 0;
}

async function authenticate(request, env) {
  const id = (request.headers.get("x-device-id") || "").trim();
  const secret = bearer(request);
  if (!id || !secret) return null;
  const dev = await dbGet(env, `dev/${id}`);
  if (!dev || !dev.secretHash) return null;
  if (!safeEqual(await hashSecret(secret), dev.secretHash)) return null;
  return { id, dev };
}

async function requirePc(request, env, pcId) {
  const auth = await authenticate(request, env);
  if (!auth) return { error: fail("设备未授权", 401) };
  if (auth.dev.kind !== "pc") return { error: fail("仅电脑端可调用", 403) };
  if (auth.id !== pcId) return { error: fail("设备 ID 不匹配", 403) };
  return { auth };
}

async function requirePhone(request, env) {
  const auth = await authenticate(request, env);
  if (!auth) return { error: fail("设备未授权", 401) };
  if (auth.dev.kind !== "phone") return { error: fail("仅手机端可调用", 403) };
  return { auth };
}

async function readJson(request) {
  try {
    const text = await request.text();
    if (!text) return {};
    const data = JSON.parse(text);
    return data && typeof data === "object" ? data : {};
  } catch {
    return null;
  }
}

// ---------------- 绑定信息 ----------------
async function pcMeta(env, pcId) {
  const meta = await dbGet(env, `pc/${pcId}/meta`);
  if (!meta || typeof meta !== "object") return null;
  if (!Array.isArray(meta.phones)) meta.phones = [];
  return meta;
}

function findPhone(meta, phoneId) {
  const list = meta && Array.isArray(meta.phones) ? meta.phones : [];
  return list.find((p) => p && p.phoneId === phoneId);
}

function publicPhone(entry) {
  const e = entry || {};
  return {
    phoneId: e.phoneId,
    name: e.name || "",
    confirm: !!e.confirm,
    // confirm = 确认设备（可确认密钥重置）；sub = 订阅设备（只读查看、可布置作业）
    role: e.role || (e.confirm ? "confirm" : "sub"),
    // 3.0.0 班级成员身份：head=班主任，teacher=任课老师，parent=家长，legacy=旧版设备
    memberRole: e.memberRole || (e.confirm ? "head" : "legacy"),
    subject: e.subject || "",
    addedAt: e.addedAt || 0,
    demotedAt: e.demotedAt || 0,
  };
}

// ---------------- 3.0.0 班级 / 成员 ----------------
function classCode() {
  let out = "";
  const bytes = new Uint8Array(6);
  crypto.getRandomValues(bytes);
  for (let i = 0; i < 6; i += 1) out += CLASS_ALPHABET[bytes[i] % CLASS_ALPHABET.length];
  return out;
}

function normalizeKey(value) {
  return String(value || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
}

function newParentKey() {
  const raw = classCode() + classCode();
  return `${raw.slice(0, 4)}-${raw.slice(4, 8)}`;
}

function cleanSubject(value) {
  return String(value || "").trim().slice(0, 20);
}

/** 老数据补齐：phones/parents/class 结构始终存在。 */
function ensureStructure(meta) {
  if (!Array.isArray(meta.phones)) meta.phones = [];
  if (!Array.isArray(meta.parents)) meta.parents = [];
  if (meta.class && typeof meta.class === "object" && !Array.isArray(meta.class.subjects)) {
    meta.class.subjects = [];
  }
  return meta;
}

/**
 * 班主任 = 拥有“确认密钥重置”权限的那台设备（meta.phones 里 role=confirm）。
 * 换绑后自动跟着新确认设备走；旧班主任降为任课老师但保留科目。
 */
function ensureHead(meta) {
  ensureStructure(meta);
  const phones = meta.phones.filter((p) => p && p.memberRole !== "parent");
  let head = phones.find((p) => p.confirm || p.role === "confirm");
  if (!head && meta.headPhoneId) {
    head = phones.find((p) => p.phoneId === meta.headPhoneId) || null;
    if (head) head.memberRole = "head";
  }
  if (!head) return null;
  for (const p of phones) {
    if (p.phoneId === head.phoneId) {
      p.memberRole = "head";
    } else if (p.memberRole === "head" || p.memberRole === undefined) {
      p.memberRole = "teacher";
      p.subject = p.subject || "";
    }
  }
  meta.headPhoneId = head.phoneId;
  return head;
}

function classInfoOf(meta) {
  const cls = (meta && meta.class) || {};
  return {
    classId: cls.id || "",
    className: cls.name || (meta && meta.name) || "",
    subjects: Array.isArray(cls.subjects) ? cls.subjects : [],
  };
}

/** 班级 ID 既接受 6 位班级号，也兼容直接输入电脑端设备 ID。 */
async function resolveClass(env, classId) {
  const raw = String(classId || "").trim();
  if (!raw) return null;
  const idx = await dbGet(env, `class/${raw.toUpperCase()}`);
  let pcId = idx && idx.pcId ? idx.pcId : "";
  if (!pcId) {
    const dev = await dbGet(env, `dev/${raw}`);
    if (dev && dev.kind === "pc") pcId = raw;
  }
  if (!pcId) return null;
  const meta = await pcMeta(env, pcId);
  if (!meta) return null;
  ensureStructure(meta);
  const cls = meta.class || (meta.class = {});
  if (!cls.id) cls.id = raw.toUpperCase();
  if (!cls.name) cls.name = meta.name || "";
  return { pcId, meta, classId: cls.id, className: cls.name || meta.name || "" };
}

async function saveClassIndex(env, code, pcId, name) {
  await dbSet(env, `class/${code}`, { pcId, name: name || "", updatedAt: Date.now() });
}

async function ensureClassRecord(env, pcId, meta, name) {
  ensureStructure(meta);
  let cls = meta.class;
  if (!cls || typeof cls !== "object") {
    cls = meta.class = { createdAt: Date.now() };
  }
  let created = false;
  if (!cls.id) {
    for (let i = 0; i < 10 && !cls.id; i += 1) {
      const candidate = classCode();
      if (!(await dbGet(env, `class/${candidate}`))) cls.id = candidate;
    }
    if (!cls.id) return null;
    cls.createdAt = Date.now();
    created = true;
  }
  if (name) cls.name = String(name).slice(0, 32);
  if (!cls.name) cls.name = meta.name || "";
  await saveClassIndex(env, cls.id, pcId, cls.name);
  if (created) await dbSet(env, `pc/${pcId}/meta`, meta);
  return cls;
}

/** 只有班主任能做的操作：返回班主任条目或 null。 */
function headOnly(auth, meta) {
  const head = ensureHead(meta);
  if (!head || head.phoneId !== auth.id) return null;
  return head;
}

function memberView(p, headId) {
  const role = p.memberRole || (p.confirm ? "head" : "legacy");
  return {
    phoneId: p.phoneId,
    name: p.name || "",
    memberRole: role,
    subject: p.subject || "",
    isHead: p.phoneId === headId,
    sid: p.sid || "",
    accountId: p.accountId || "",
    addedAt: p.addedAt || 0,
  };
}

async function classRoster(env, pcId) {
  const roster = await dbGet(env, `roster/${pcId}`);
  const students = roster && Array.isArray(roster.students) ? roster.students : [];
  return students
    .filter((s) => s && s.sid)
    .map((s) => ({ sid: String(s.sid), name: String(s.name || "") }));
}

async function listJson(env, prefix) {
  const items = [];
  for (const key of await dbList(env, prefix)) {
    const data = await dbGet(env, key);
    if (data) items.push({ key, data });
  }
  return items;
}

// ---------------- 设备 ----------------
async function register(request, env) {
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const kind = body.kind === "pc" ? "pc" : body.kind === "phone" ? "phone" : "";
  if (!kind) return fail("kind 必须是 pc 或 phone");

  const id = crypto.randomUUID();
  const secret = newSecret();
  const dev = {
    id,
    kind,
    name: String(body.name || "").slice(0, 32),
    secretHash: await hashSecret(secret),
    createdAt: Date.now(),
  };
  await dbSet(env, `dev/${id}`, dev);
  return json({ ok: true, deviceId: id, secret, kind });
}

// ---------------- 绑定（电脑输入手机 ID → 手机确认） ----------------
async function createBind(request, env) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  if (auth.dev.kind !== "pc") return fail("仅电脑端可发起绑定", 403);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const phoneId = String(body.phoneId || "").trim();
  const pub = String(body.pub || "").trim();
  if (!phoneId || !pub) return fail("缺少 phoneId 或 pub");

  const phoneDev = await dbGet(env, `dev/${phoneId}`);
  if (!phoneDev || phoneDev.kind !== "phone") return fail("手机端未注册", 404);

  const meta = (await pcMeta(env, auth.id)) || {
    name: auth.dev.name || "",
    createdAt: Date.now(),
    phones: [],
  };
  meta.pub = pub;                       // 电脑端 DH 公钥，供手机输入电脑 ID 主动订阅时获取
  const bound = findPhone(meta, phoneId);
  if (bound) {
    // 这台手机之前就绑定过：直接更新公钥，不用再确认，并设为本机的重置密钥确认设备
    bound.pub = pub;
    bound.confirm = true;
    bound.role = "confirm";
    delete bound.demotedAt;
    meta.resetPhoneId = phoneId;
    for (const p of meta.phones) {
      p.confirm = p.phoneId === phoneId;
      if (p.phoneId !== phoneId) {
        // 换绑后旧设备降级为订阅：继续收数据，但不能确认密钥重置
        if (p.role !== "sub") p.demotedAt = Date.now();
        p.role = "sub";
      }
    }
    ensureHead(meta);
    await dbSet(env, `pc/${auth.id}/meta`, meta);
    return json({
      ok: true, requestId: "", status: "approved",
      phoneName: bound.name || "", pcName: meta.name || "",
    });
  }

  if (meta.resetPhoneId && meta.resetPhoneId !== phoneId && body.replace !== true) {
    return fail("已有确认设备，换绑需先在电脑端验证教师密钥", 409);
  }

  const requestId = crypto.randomUUID();
  await dbSet(env, `req/${phoneId}/${requestId}`, {
    requestId,
    pcId: auth.id,
    pcName: meta.name || "",
    phoneId,
    phoneName: phoneDev.name || "",
    pcPub: pub,
    replace: body.replace === true,
    status: "pending",
    createdAt: Date.now(),
  });
  return json({ ok: true, requestId, status: "pending" });
}

async function bindStatus(request, env, phoneId, requestId) {
  const auth = await authenticate(request, env);
  if (!auth || auth.dev.kind !== "pc") return fail("设备未授权", 401);

  const key = `req/${phoneId}/${requestId}`;
  const requestInfo = await dbGet(env, key);
  if (!requestInfo || requestInfo.pcId !== auth.id) return fail("绑定申请不存在", 404);
  if (requestInfo.status === "pending" && Date.now() - (requestInfo.createdAt || 0) > PAIR_TTL_MS) {
    requestInfo.status = "expired";
    await dbSet(env, key, requestInfo);
  }
  return json({
    ok: true,
    status: requestInfo.status,
    phoneName: requestInfo.phoneName || "",
    pcName: requestInfo.pcName || "",
  });
}

async function phoneInbox(request, env) {
  const guard = await requirePhone(request, env);
  if (guard.error) return guard.error;

  const now = Date.now();
  const requests = [];
  for (const { key, data } of await listJson(env, `req/${guard.auth.id}/`)) {
    if (data.status !== "pending") continue;
    if (now - (data.createdAt || 0) > PAIR_TTL_MS) {
      data.status = "expired";
      await dbSet(env, key, data);
      continue;
    }
    requests.push({
      requestId: data.requestId,
      pcId: data.pcId,
      pcName: data.pcName || "",
      pcPub: data.pcPub || "",
      createdAt: data.createdAt,
    });
  }
  requests.sort((a, b) => b.createdAt - a.createdAt);
  return json({ ok: true, requests });
}

async function decideBind(request, env, requestId) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  if (auth.dev.kind !== "phone") return fail("仅手机端可确认绑定", 403);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const approve = body.approve === true;
  const pub = String(body.pub || "").trim();
  if (approve && !pub) return fail("同意绑定时必须带上手机公钥");

  const key = `req/${auth.id}/${requestId}`;
  const requestInfo = await dbGet(env, key);
  if (!requestInfo) return fail("绑定申请不存在", 404);
  if (requestInfo.status !== "pending") return fail("该申请已处理", 409);

  if (!approve) {
    requestInfo.status = "denied";
    requestInfo.decidedAt = Date.now();
    await dbSet(env, key, requestInfo);
    return json({ ok: true, status: "denied" });
  }

  const pcId = requestInfo.pcId;
  const meta = (await pcMeta(env, pcId)) || {
    name: requestInfo.pcName || "",
    createdAt: Date.now(),
    phones: [],
  };
  // 允许一台电脑被多台手机订阅；这次确认的手机成为“重置密钥确认设备”。
  // 其他订阅手机继续接收数据与作业，但不能再确认密钥重置。
  const name = auth.dev.name || requestInfo.phoneName || "";
  const existing = findPhone(meta, auth.id);
  if (existing) {
    existing.pub = pub;
    existing.name = name || existing.name || "";
    existing.confirm = true;
    existing.role = "confirm";
    delete existing.demotedAt;
  } else {
    meta.phones.push({
      phoneId: auth.id,
      name,
      pub,
      confirm: true,
      role: "confirm",
      addedAt: Date.now(),
    });
  }
  meta.resetPhoneId = auth.id;
  for (const p of meta.phones) {
    p.confirm = p.phoneId === auth.id;
    if (p.phoneId !== auth.id) {
      // 换绑后旧设备降级为订阅（只读），保留数据推送
      if (p.role !== "sub") p.demotedAt = Date.now();
      p.role = "sub";
    }
  }
  ensureHead(meta);
  await dbSet(env, `pc/${pcId}/meta`, meta);

  requestInfo.status = "approved";
  requestInfo.decidedAt = Date.now();
  await dbSet(env, key, requestInfo);
  return json({
    ok: true, status: "approved",
    pcId, pcName: meta.name || "", pcPub: requestInfo.pcPub,
  });
}

// ---------------- 已绑定手机管理 ----------------
async function listPhones(request, env, pcId) {
  const guard = await requirePc(request, env, pcId);
  if (guard.error) return guard.error;
  let meta = await pcMeta(env, pcId);
  if (meta) {
    ensureStructure(meta);
    const head = ensureHead(meta);
    await dbSet(env, `pc/${pcId}/meta`, meta);
    const list = meta.phones;
    const phones = list.map((p) => ({ ...publicPhone(p), pub: (p && p.pub) || "" }));
    const headId = head ? head.phoneId : "";
    return json({
      ok: true,
      phones,
      members: list.map((p) => memberView(p, headId)),
      resetPhoneId: meta.resetPhoneId || "",
      class: classInfoOf(meta),
      // 家长账号：只下发哈希，电脑端据此在校内局域网校验家长登录
      parents: meta.parents.map((a) => ({
        accountId: a.accountId,
        name: a.name || "",
        sid: a.sid || "",
        studentName: a.studentName || "",
        keyHash: a.keyHash || "",
        boundPhoneId: a.boundPhoneId || "",
      })),
      headPhoneId: headId,
    });
  }
  return json({ ok: true, phones: [], members: [], resetPhoneId: "", class: {}, parents: [] });
}

async function revokePhone(request, env, pcId, phoneId) {
  const guard = await requirePc(request, env, pcId);
  if (guard.error) return guard.error;

  const meta = await pcMeta(env, pcId);
  if (!meta) return fail("电脑端未初始化", 404);
  meta.phones = meta.phones.filter((p) => p.phoneId !== phoneId);
  await dbSet(env, `pc/${pcId}/meta`, meta);
  await dbDelete(env, `snap/${pcId}/${phoneId}`);
  for (const item of await listJson(env, `act/${pcId}/`)) {
    if (item.data.phoneId === phoneId) await dbDelete(env, item.key);
  }
  return json({ ok: true });
}

// ---------------- 电脑公钥 / 手机主动订阅 ----------------
async function savePcPub(request, env, pcId) {
  const guard = await requirePc(request, env, pcId);
  if (guard.error) return guard.error;

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const pub = String(body.pub || "").trim();
  if (!pub) return fail("缺少 pub");

  const meta = (await pcMeta(env, pcId)) || {
    name: guard.auth.dev.name || "",
    createdAt: Date.now(),
    phones: [],
  };
  meta.pub = pub;
  await dbSet(env, `pc/${pcId}/meta`, meta);
  return json({ ok: true });
}

async function pcInfo(request, env, pcId) {
  const guard = await requirePhone(request, env);
  if (guard.error) return guard.error;

  const dev = await dbGet(env, `dev/${pcId}`);
  if (!dev || dev.kind !== "pc") return fail("电脑 ID 不存在", 404);
  const meta = await pcMeta(env, pcId);
  const mine = findPhone(meta, guard.auth.id);
  if (meta) ensureStructure(meta);
  const head = meta ? ensureHead(meta) : null;
  const info = classInfoOf(meta);
  return json({
    ok: true,
    pcId,
    pcName: (meta && meta.name) || dev.name || "",
    pub: (meta && meta.pub) || "",
    // 当前手机在这台电脑上的身份：confirm 可确认密钥重置，sub 为只读订阅
    role: mine ? (mine.role || (mine.confirm ? "confirm" : "sub")) : "",
    isResetDevice: !!meta && meta.resetPhoneId === guard.auth.id,
    // 3.0.0：班级身份与科目
    classId: info.classId,
    className: info.className,
    subjects: info.subjects,
    memberRole: mine ? (mine.memberRole || (mine.confirm ? "head" : "legacy")) : "",
    isHead: !!mine && !!head && mine.phoneId === head.phoneId,
    subject: mine ? mine.subject || "" : "",
  });
}

// 手机输入电脑 ID 主动订阅：加入该电脑的接收列表，电脑端下一轮就会给它加密上传
async function subscribe(request, env, pcId) {
  const guard = await requirePhone(request, env);
  if (guard.error) return guard.error;

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const pub = String(body.pub || "").trim();
  if (!pub) return fail("缺少手机公钥");

  const dev = await dbGet(env, `dev/${pcId}`);
  if (!dev || dev.kind !== "pc") return fail("电脑 ID 不存在", 404);

  const meta = (await pcMeta(env, pcId)) || {
    name: dev.name || "",
    createdAt: Date.now(),
    phones: [],
  };
  if (!meta.pub) return fail("电脑尚未上线：请先在电脑端打开一次程序再添加", 409);

  const name = String(body.name || "").slice(0, 32);
  const existing = findPhone(meta, guard.auth.id);
  if (existing) {
    existing.pub = pub;
    if (name) existing.name = name;
    if (!existing.role) existing.role = existing.confirm ? "confirm" : "sub";
  } else {
    // 主动订阅只接收数据/作业，不自动成为“重置密钥确认设备”
    meta.phones.push({
      phoneId: guard.auth.id,
      name: name || guard.auth.dev.name || "",
      pub,
      confirm: false,
      role: "sub",
      addedAt: Date.now(),
    });
  }
  await dbSet(env, `pc/${pcId}/meta`, meta);
  return json({
    ok: true,
    pcId,
    pcName: meta.name || dev.name || "",
    pcPub: meta.pub,
  });
}

// ---------------- 3.0.0 班级注册 / 名单 ----------------
async function registerClass(request, env) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  if (auth.dev.kind !== "pc") return fail("仅电脑端可注册班级", 403);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const meta = (await pcMeta(env, auth.id)) || {
    name: auth.dev.name || "",
    createdAt: Date.now(),
    phones: [],
  };
  const name = String(body.name || body.className || meta.name || "").slice(0, 32);
  if (name) meta.name = name;
  ensureStructure(meta);
  ensureHead(meta);
  const cls = await ensureClassRecord(env, auth.id, meta, name);
  if (!cls) return fail("班级号生成失败，请重试", 500);
  await dbSet(env, `pc/${auth.id}/meta`, meta);

  if (Array.isArray(body.students)) {
    const students = body.students
      .filter((s) => s && (s.sid || s.name))
      .map((s) => ({ sid: String(s.sid || ""), name: String(s.name || "").slice(0, 24) }));
    await dbSet(env, `roster/${auth.id}`, { students, className: cls.name || "", updatedAt: Date.now() });
  }
  return json({
    ok: true, classId: cls.id, className: cls.name || "",
    subjects: cls.subjects || [],
  });
}

async function uploadRoster(request, env) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  if (auth.dev.kind !== "pc") return fail("仅电脑端可上传名单", 403);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const students = (Array.isArray(body.students) ? body.students : [])
    .filter((s) => s && (s.sid || s.name))
    .map((s) => ({ sid: String(s.sid || ""), name: String(s.name || "").slice(0, 24) }));

  const meta = await pcMeta(env, auth.id);
  ensureStructure(meta || { });
  if (meta) {
    ensureHead(meta);
    if (body.className) meta.name = String(body.className).slice(0, 32);
    await dbSet(env, `pc/${auth.id}/meta`, meta);
  }
  await dbSet(env, `roster/${auth.id}`, {
    students,
    className: String(body.className || (meta && meta.name) || "").slice(0, 32),
    updatedAt: Date.now(),
  });
  if (meta && meta.class && meta.class.id && body.className) {
    meta.class.name = String(body.className).slice(0, 32);
    await dbSet(env, `pc/${auth.id}/meta`, meta);
    await saveClassIndex(env, meta.class.id, auth.id, meta.class.name);
  }
  return json({ ok: true, count: students.length });
}

/** 公开查询：班级 -> 班级名、预设科目、学生名单（家长登录时选学生用）。 */
async function classLookup(env, classId) {
  const found = await resolveClass(env, classId);
  if (!found) return fail("班级不存在，请核对班级 ID", 404);
  const students = await classRoster(env, found.pcId);
  return json({
    ok: true,
    classId: found.classId,
    className: found.className,
    subjects: classInfoOf(found.meta).subjects,
    students,
  });
}

// ---------------- 3.0.0 教师加入 / 科目 ----------------
async function teacherJoin(request, env, classId) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  if (auth.dev.kind !== "phone") return fail("仅教师端可申请加入", 403);

  const found = await resolveClass(env, classId);
  if (!found) return fail("班级不存在，请核对班级 ID", 404);
  const { pcId, meta } = found;
  const head = ensureHead(meta);
  if (!head) return fail("班主任还未绑定电脑，请稍后再试", 409);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const pub = String(body.pub || "").trim();
  if (!pub) return fail("缺少教师端公钥");
  const name = String(body.name || auth.dev.name || "").slice(0, 32);

  const mine = findPhone(meta, auth.id);
  if (mine && (mine.phoneId === head.phoneId || mine.memberRole === "head")) {
    await dbSet(env, `pc/${pcId}/meta`, meta);
    return json({
      ok: true, status: "head", classId: found.classId, className: found.className,
      pcId, pcPub: meta.pub || "",
    });
  }
  if (mine && mine.memberRole === "teacher") {
    await dbSet(env, `pc/${pcId}/meta`, meta);
    return json({
      ok: true, status: "teacher", classId: found.classId,
      className: found.className, subject: mine.subject || "",
      pcId, pcPub: meta.pub || "",
    });
  }

  // 同一台设备重复申请：沿用未过期的旧申请
  for (const { key, data } of await listJson(env, `join/${head.phoneId}/`)) {
    if (data.status === "pending" && data.phoneId === auth.id
        && Date.now() - (data.createdAt || 0) <= TEACHER_TTL_MS) {
      return json({ ok: true, status: "pending", requestId: data.requestId, classId: found.classId });
    }
  }

  const requestId = crypto.randomUUID();
  await dbSet(env, `join/${head.phoneId}/${requestId}`, {
    requestId,
    kind: "teacher",
    pcId,
    classId: found.classId,
    className: found.className,
    phoneId: auth.id,
    phoneName: name,
    pub,
    subject: "",
    status: "pending",
    createdAt: Date.now(),
  });
  return json({ ok: true, status: "pending", requestId, classId: found.classId, className: found.className });
}

async function classMe(request, env, classId) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  const found = await resolveClass(env, classId);
  if (!found) return fail("班级不存在", 404);
  const { meta } = found;
  const head = ensureHead(meta);
  ensureStructure(meta);
  await dbSet(env, `pc/${found.pcId}/meta`, meta);
  const mine = findPhone(meta, auth.id);
  const headId = head ? head.phoneId : "";
  const subjects = classInfoOf(meta).subjects;
  let pending = null;
  for (const { data } of await listJson(env, `join/${headId}/`)) {
    if (data.status === "pending" && data.phoneId === auth.id
        && Date.now() - (data.createdAt || 0) <= TEACHER_TTL_MS) {
      pending = data;
      break;
    }
  }
  return json({
    ok: true,
    classId: found.classId,
    className: found.className,
    pcId: found.pcId,
    pcPub: meta.pub || "",
    subjects,
    headName: head ? head.name || "" : "",
    isHead: !!mine && mine.phoneId === headId,
    memberRole: mine ? (mine.memberRole || (mine.confirm ? "head" : "legacy")) : "none",
    subject: mine ? mine.subject || "" : "",
    pendingKind: pending ? pending.kind : "",
    pendingSubject: pending ? pending.subject || "" : "",
    teachers: meta.phones
      .filter((p) => p && p.memberRole !== "parent" && p.phoneId !== headId)
      .map((p) => ({ phoneId: p.phoneId, name: p.name || "", subject: p.subject || "" })),
  });
}

async function setSubject(request, env, classId) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  const found = await resolveClass(env, classId);
  if (!found) return fail("班级不存在", 404);
  const { pcId, meta } = found;
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const subject = cleanSubject(body.subject);
  if (!subject) return fail("请填写科目");
  const head = ensureHead(meta);
  if (!head) return fail("班主任还未绑定电脑", 409);
  const mine = findPhone(meta, auth.id);
  if (!mine) return fail("请先加入班级", 403);

  if (!Array.isArray(meta.class.subjects)) meta.class.subjects = [];
  if (subject && !meta.class.subjects.includes(subject)) meta.class.subjects.push(subject);

  if (mine.phoneId === head.phoneId) {
    mine.subject = subject;
    await dbSet(env, `pc/${pcId}/meta`, meta);
    return json({ ok: true, status: "set", subject });
  }
  // 其他老师改科目：向班主任发申请
  const requestId = crypto.randomUUID();
  await dbSet(env, `join/${head.phoneId}/${requestId}`, {
    requestId,
    kind: "subject",
    pcId,
    classId: found.classId,
    className: found.className,
    phoneId: auth.id,
    phoneName: mine.name || auth.dev.name || "",
    pub: mine.pub || "",
    subject,
    status: "pending",
    createdAt: Date.now(),
  });
  await dbSet(env, `pc/${pcId}/meta`, meta);
  return json({ ok: true, status: "pending", subject });
}

async function teacherInbox(request, env) {
  const guard = await requirePhone(request, env);
  if (guard.error) return guard.error;
  const items = [];
  const now = Date.now();
  for (const { key, data } of await listJson(env, `join/${guard.auth.id}/`)) {
    if (data.status !== "pending") continue;
    if (now - (data.createdAt || 0) > TEACHER_TTL_MS) {
      data.status = "expired";
      await dbSet(env, key, data);
      continue;
    }
    items.push({
      requestId: data.requestId,
      kind: data.kind || "teacher",
      className: data.className || "",
      phoneName: data.phoneName || "",
      subject: data.subject || "",
      createdAt: data.createdAt,
      expiresAt: (data.createdAt || 0) + TEACHER_TTL_MS,
    });
  }
  items.sort((a, b) => b.createdAt - a.createdAt);
  return json({ ok: true, requests: items });
}

async function decideTeacherRequest(request, env, requestId) {
  const guard = await requirePhone(request, env);
  if (guard.error) return guard.error;

  const key = `join/${guard.auth.id}/${requestId}`;
  const item = await dbGet(env, key);
  if (!item) return fail("申请不存在", 404);
  if (item.status !== "pending") return fail("该申请已处理", 409);
  if (Date.now() - (item.createdAt || 0) > TEACHER_TTL_MS) {
    item.status = "expired";
    await dbSet(env, key, item);
    return fail("该申请已超过 1 小时，已过期", 410);
  }

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const approve = body.approve === true;
  const subject = cleanSubject(body.subject);

  const meta = await pcMeta(env, item.pcId);
  if (!meta) return fail("班级数据不存在", 404);
  const head = ensureHead(meta);
  if (!head || head.phoneId !== guard.auth.id) return fail("只有班主任可以审批", 403);

  if (!approve) {
    item.status = "denied";
    item.decidedAt = Date.now();
    await dbSet(env, key, item);
    return json({ ok: true, status: "denied" });
  }
  if (item.kind === "teacher" && !subject) return fail("请先为该老师选择科目");

  ensureStructure(meta);
  const target = findPhone(meta, item.phoneId);
  if (item.kind === "teacher") {
    if (target) {
      target.pub = item.pub || target.pub || "";
      target.name = item.phoneName || target.name || "";
      target.role = "sub";
      target.confirm = false;
      target.memberRole = "teacher";
      target.subject = subject;
      target.addedAt = target.addedAt || Date.now();
    } else {
      meta.phones.push({
        phoneId: item.phoneId,
        name: item.phoneName || "",
        pub: item.pub || "",
        role: "sub",
        confirm: false,
        memberRole: "teacher",
        subject,
        addedAt: Date.now(),
      });
    }
    if (!Array.isArray(meta.class.subjects)) meta.class.subjects = [];
    if (subject && !meta.class.subjects.includes(subject)) meta.class.subjects.push(subject);
  } else if (item.kind === "subject") {
    if (!target) return fail("该老师已不在班级里", 404);
    target.subject = subject;
    if (!meta.class.subjects.includes(subject)) meta.class.subjects.push(subject);
  }
  await dbSet(env, `pc/${item.pcId}/meta`, meta);

  item.status = "approved";
  item.subject = subject;
  item.decidedAt = Date.now();
  await dbSet(env, key, item);
  return json({ ok: true, status: "approved", subject });
}

async function setTeacherSubject(request, env, classId, phoneId) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  if (auth.dev.kind !== "phone") return fail("仅教师端可操作", 403);
  const found = await resolveClass(env, classId);
  if (!found) return fail("班级不存在", 404);
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const subject = cleanSubject(body.subject);
  if (!subject) return fail("请填写科目");
  const head = headOnly(auth, found.meta);
  if (!head) return fail("只有班主任可以改老师科目", 403);
  const target = findPhone(found.meta, phoneId);
  if (!target || target.memberRole === "parent") return fail("该老师不在班级里", 404);
  if (target.phoneId === head.phoneId) return fail("班主任的科目请在自己页面设置", 400);
  target.subject = subject;
  if (!Array.isArray(found.meta.class.subjects)) found.meta.class.subjects = [];
  if (!found.meta.class.subjects.includes(subject)) found.meta.class.subjects.push(subject);
  await dbSet(env, `pc/${found.pcId}/meta`, found.meta);
  return json({ ok: true, subject });
}

async function removeTeacher(request, env, classId, phoneId) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  const found = await resolveClass(env, classId);
  if (!found) return fail("班级不存在", 404);
  const head = headOnly(auth, found.meta);
  if (!head) return fail("只有班主任可以移除老师", 403);
  const target = findPhone(found.meta, phoneId);
  if (!target) return fail("该老师不在班级里", 404);
  if (target.phoneId === head.phoneId) return fail("不能移除班主任", 400);
  found.meta.phones = found.meta.phones.filter((p) => p.phoneId !== phoneId);
  await dbSet(env, `pc/${found.pcId}/meta`, found.meta);
  await dbDelete(env, `snap/${found.pcId}/${phoneId}`);
  return json({ ok: true });
}

// ---------------- 3.0.0 家长账号 ----------------
async function parentsGuard(request, env, classId) {
  const auth = await authenticate(request, env);
  if (!auth) return { error: fail("设备未授权", 401) };
  if (auth.dev.kind !== "phone") return { error: fail("仅教师端可管理家长账号", 403) };
  const found = await resolveClass(env, classId);
  if (!found) return { error: fail("班级不存在", 404) };
  if (!headOnly(auth, found.meta)) return { error: fail("只有班主任可以管理家长账号", 403) };
  ensureStructure(found.meta);
  return { auth, found };
}

async function listParents(request, env, classId) {
  const guard = await parentsGuard(request, env, classId);
  if (guard.error) return guard.error;
  const { meta } = guard.found;
  return json({
    ok: true,
    accounts: meta.parents.map((a) => ({
      accountId: a.accountId,
      name: a.name || "",
      sid: a.sid || "",
      studentName: a.studentName || "",
      key: a.key || "",
      bound: !!a.boundPhoneId,
      boundAt: a.boundAt || 0,
      createdAt: a.createdAt || 0,
    })),
  });
}

async function createParents(request, env, classId) {
  const guard = await parentsGuard(request, env, classId);
  if (guard.error) return guard.error;
  const { pcId, meta } = guard.found;
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");

  const roster = await classRoster(env, pcId);
  const nameOf = {};
  for (const s of roster) nameOf[s.sid] = s.name;

  const list = Array.isArray(body.accounts) ? body.accounts : [];
  if (!list.length) return fail("请先选择学生");
  const created = [];
  for (const raw of list) {
    const sid = String((raw && raw.sid) || "").trim();
    if (!sid) continue;
    const key = newParentKey();
    const account = {
      accountId: crypto.randomUUID(),
      name: String((raw && raw.name) || "").slice(0, 20),
      sid,
      studentName: String((raw && raw.studentName) || nameOf[sid] || "").slice(0, 24),
      key,
      keyHash: await hashSecret(normalizeKey(key)),
      createdAt: Date.now(),
      boundPhoneId: "",
    };
    meta.parents.push(account);
    created.push({
      accountId: account.accountId,
      name: account.name,
      sid: account.sid,
      studentName: account.studentName,
      key: account.key,
    });
  }
  if (!created.length) return fail("没有有效的学生");
  await dbSet(env, `pc/${pcId}/meta`, meta);
  return json({ ok: true, accounts: created });
}

async function deleteParent(request, env, classId, accountId) {
  const guard = await parentsGuard(request, env, classId);
  if (guard.error) return guard.error;
  const { pcId, meta } = guard.found;
  const account = meta.parents.find((a) => a.accountId === accountId);
  if (!account) return fail("家长账号不存在", 404);
  meta.parents = meta.parents.filter((a) => a.accountId !== accountId);
  if (account.boundPhoneId) {
    meta.phones = meta.phones.filter((p) => p.phoneId !== account.boundPhoneId);
    await dbDelete(env, `snap/${pcId}/${account.boundPhoneId}`);
  }
  await dbSet(env, `pc/${pcId}/meta`, meta);
  return json({ ok: true });
}

/** 解绑：密钥保留，可换一台设备重新登录。 */
async function unbindParent(request, env, classId, accountId) {
  const guard = await parentsGuard(request, env, classId);
  if (guard.error) return guard.error;
  const { pcId, meta } = guard.found;
  const account = meta.parents.find((a) => a.accountId === accountId);
  if (!account) return fail("家长账号不存在", 404);
  if (account.boundPhoneId) {
    meta.phones = meta.phones.filter((p) => p.phoneId !== account.boundPhoneId);
    await dbDelete(env, `snap/${pcId}/${account.boundPhoneId}`);
    account.boundPhoneId = "";
    account.boundAt = 0;
  }
  await dbSet(env, `pc/${pcId}/meta`, meta);
  return json({ ok: true });
}

/** 家长登录：班级 ID + 学生 + 专属密钥；一个密钥只能绑一台设备。 */
async function parentLogin(request, env) {
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const classId = String(body.classId || "").trim();
  const sid = String(body.sid || "").trim();
  const key = normalizeKey(body.key);
  const pub = String(body.pub || "").trim();
  if (!classId || !sid || !key) return fail("请填写班级 ID、学生和密钥");
  if (!pub) return fail("缺少家长端公钥");

  const found = await resolveClass(env, classId);
  if (!found) return fail("班级不存在，请核对班级 ID", 404);
  const { pcId, meta } = found;
  ensureStructure(meta);

  const keyHash = await hashSecret(key);
  const account = meta.parents.find((a) => a.sid === sid && a.keyHash === keyHash);
  if (!account) return fail("学生或密钥不正确", 403);
  if (account.boundPhoneId) {
    return fail("该密钥已绑定其他设备，请联系班主任解绑", 409);
  }

  const id = crypto.randomUUID();
  const secret = newSecret();
  const name = String(body.name || "").slice(0, 32) || "家长设备";
  await dbSet(env, `dev/${id}`, {
    id,
    kind: "parent",
    name,
    pcId,
    sid,
    accountId: account.accountId,
    secretHash: await hashSecret(secret),
    createdAt: Date.now(),
  });

  meta.phones = meta.phones.filter((p) => p.phoneId !== id);
  meta.phones.push({
    phoneId: id,
    name,
    pub,
    role: "sub",
    confirm: false,
    memberRole: "parent",
    sid: account.sid,
    accountId: account.accountId,
    addedAt: Date.now(),
  });
  account.boundPhoneId = id;
  account.boundAt = Date.now();
  await dbSet(env, `pc/${pcId}/meta`, meta);

  return json({
    ok: true,
    deviceId: id,
    secret,
    kind: "parent",
    pcId,
    pcPub: meta.pub || "",
    classId: found.classId,
    className: found.className,
    sid: account.sid,
    studentName: account.studentName || "",
  });
}

async function parentMe(request, env) {
  const auth = await authenticate(request, env);
  if (!auth) return fail("设备未授权", 401);
  if (auth.dev.kind !== "parent") return fail("仅家长端可调用", 403);
  const pcId = String(auth.dev.pcId || "");
  const meta = pcId ? await pcMeta(env, pcId) : null;
  if (!meta) return fail("班级数据不存在", 404);
  const mine = findPhone(meta, auth.id);
  if (!mine) return fail("账号已被班主任移除", 403);
  const info = classInfoOf(meta);
  return json({
    ok: true,
    pcId,
    classId: info.classId,
    className: info.className,
    sid: mine.sid || auth.dev.sid || "",
    studentName: (meta.parents.find((a) => a.accountId === mine.accountId) || {}).studentName || "",
  });
}

async function requireMemberDevice(request, env) {
  const auth = await authenticate(request, env);
  if (!auth) return { error: fail("设备未授权", 401) };
  if (auth.dev.kind === "phone" || auth.dev.kind === "parent") return { auth };
  return { error: fail("仅手机端可调用", 403) };
}

// ---------------- 快照 ----------------
async function putSnapshot(request, env, pcId, phoneId) {
  const guard = await requirePc(request, env, pcId);
  if (guard.error) return guard.error;

  const meta = await pcMeta(env, pcId);
  if (!meta || !findPhone(meta, phoneId)) return fail("该手机未绑定", 403);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const cipher = String(body.cipher || "");
  if (!cipher) return fail("缺少 cipher");

  await dbSet(env, `snap/${pcId}/${phoneId}`, {
    cipher,
    version: String(body.version || ""),
    updatedAt: Date.now(),
    etag: await etagOf(cipher),
  });
  return json({ ok: true });
}

async function getSnapshot(request, env, pcId) {
  const guard = await requireMemberDevice(request, env);
  if (guard.error) return guard.error;

  const meta = await pcMeta(env, pcId);
  if (!meta || !findPhone(meta, guard.auth.id)) return fail("未绑定该电脑", 403);

  const snap = await dbGet(env, `snap/${pcId}/${guard.auth.id}`);
  if (!snap) return json({ ok: true, exists: false });

  // 未变化判断：客户端带 since（上次的 updatedAt）或 etag 时只回一个小包
  let etag = snap.etag;
  if (!etag) {
    // 旧记录没有 etag：补算一次并写回，避免每次轮询都重复哈希
    etag = await etagOf(snap.cipher);
    snap.etag = etag;
    await dbSet(env, `snap/${pcId}/${guard.auth.id}`, snap);
  }
  const url = new URL(request.url);
  const since = Number(url.searchParams.get("since") || 0);
  const clientEtag = (url.searchParams.get("etag") || "").replace(/"/g, "");
  const ifNoneMatch = (request.headers.get("if-none-match") || "").replace(/"/g, "");
  const updatedAt = Number(snap.updatedAt || 0);
  const unchanged =
    (clientEtag && clientEtag === etag) ||
    (since > 0 && updatedAt > 0 && updatedAt <= since) ||
    (ifNoneMatch && ifNoneMatch === etag);

  const headers = { ...JSON_HEADERS, etag: `"${etag}"` };
  if (unchanged) {
    if (ifNoneMatch) return new Response(null, { status: 304, headers });
    return new Response(JSON.stringify({
      ok: true, exists: true, changed: false, updatedAt, etag,
    }), { status: 200, headers });
  }
  return new Response(JSON.stringify({
    ok: true, exists: true, changed: true,
    cipher: snap.cipher, version: snap.version, updatedAt, etag,
  }), { status: 200, headers });
}

// ---------------- 快照变化推送（SSE） ----------------
// Cloudflare 各 isolate 之间不共享内存，无法像自建 Node 那样广播，
// 这里用“有界流”：连接建立后每 4 秒读一次 D1，变了就发事件，没变发心跳，
// 25 秒后主动结束，客户端带 since 立即重连（相当于一条持续的长轮询）。
const STREAM_TICK_MS = 4000;
const STREAM_WINDOW_MS = 25 * 1000;

async function streamSnapshot(request, env, pcId) {
  const guard = await requireMemberDevice(request, env);
  if (guard.error) return guard.error;

  const meta = await pcMeta(env, pcId);
  if (!meta || !findPhone(meta, guard.auth.id)) return fail("未绑定该电脑", 403);

  const phoneId = guard.auth.id;
  const since = Number(new URL(request.url).searchParams.get("since") || 0);
  const encoder = new TextEncoder();
  let timer = null;

  const stream = new ReadableStream({
    start(controller) {
      let closed = false;
      let lastSeen = since;
      const startedAt = Date.now();
      const sendText = (text) => {
        if (closed) return false;
        try {
          controller.enqueue(encoder.encode(text));
          return true;
        } catch {
          closed = true;
          return false;
        }
      };
      const close = () => {
        if (closed) return;
        closed = true;
        if (timer) clearTimeout(timer);
        timer = null;
        try {
          controller.close();
        } catch {
          // 已关闭
        }
      };
      const tick = async () => {
        if (closed) return;
        try {
          const snap = await dbGet(env, `snap/${pcId}/${phoneId}`);
          const updatedAt = Number((snap && snap.updatedAt) || 0);
          if (snap && updatedAt > lastSeen) {
            lastSeen = updatedAt;
            sendText(`data: ${JSON.stringify({
              v: 1, changed: true, updatedAt, etag: snap.etag || "",
            })}\n\n`);
          } else {
            sendText(": ping\n\n");
          }
        } catch {
          sendText(": ping\n\n");
        }
        if (closed) return;
        if (Date.now() - startedAt >= STREAM_WINDOW_MS) {
          close();
          return;
        }
        timer = setTimeout(tick, STREAM_TICK_MS);
      };

      sendText("retry: 1500\n\n");
      sendText(`data: ${JSON.stringify({ v: 1, hello: true, at: Date.now() })}\n\n`);
      timer = setTimeout(tick, STREAM_TICK_MS);
    },
    cancel() {
      if (timer) clearTimeout(timer);
      timer = null;
    },
  });

  // 注意：不要设置 Connection 头，由运行时管理
  return new Response(stream, {
    status: 200,
    headers: {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-store, no-transform",
      "x-accel-buffering": "no",
    },
  });
}

// ---------------- 手机 -> 电脑 指令 ----------------
async function postAction(request, env, pcId) {
  const guard = await requirePhone(request, env);
  if (guard.error) return guard.error;

  const meta = await pcMeta(env, pcId);
  if (!meta || !findPhone(meta, guard.auth.id)) return fail("未绑定该电脑", 403);
  // 家长端只能看自己孩子的数据，不能布置作业或确认任何请求
  if ((guard.auth.dev.kind === "parent")) return fail("家长端只能查看", 403);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const cipher = String(body.cipher || "");
  if (!cipher) return fail("缺少 cipher");

  const id = crypto.randomUUID();
  await dbSet(env, `act/${pcId}/${id}`, {
    id,
    phoneId: guard.auth.id,
    cipher,
    createdAt: Date.now(),
  });
  return json({ ok: true, id });
}

async function listActions(request, env, pcId) {
  const guard = await requirePc(request, env, pcId);
  if (guard.error) return guard.error;

  const actions = (await listJson(env, `act/${pcId}/`))
    .map(({ data }) => data)
    .sort((a, b) => (a.createdAt || 0) - (b.createdAt || 0))
    .slice(0, MAX_ACTIONS)
    .map((a) => ({ id: a.id, phoneId: a.phoneId, cipher: a.cipher, createdAt: a.createdAt }));
  return json({ ok: true, actions });
}

async function deleteAction(request, env, pcId, actionId) {
  const guard = await requirePc(request, env, pcId);
  if (guard.error) return guard.error;
  await dbDelete(env, `act/${pcId}/${actionId}`);
  return json({ ok: true });
}

// ---------------- 路由 ----------------
export async function onRequest(context) {
  const { request, env, params } = context;
  try {
    const seg = Array.isArray(params.path) ? params.path : params.path ? [params.path] : [];
    const method = request.method.toUpperCase();

    if (seg.length === 1 && seg[0] === "health") {
      // ?store=1 用于排查存储：写一条探针再读回
      if (new URL(request.url).searchParams.get("store") === "1") {
        try {
          await dbSet(env, "probe/health", { t: Date.now() });
          const back = await dbGet(env, "probe/health");
          return json({ ok: !!back, store: "d1" });
        } catch (err) {
          return json({ ok: false, store: "error", error: String((err && err.message) || err).slice(0, 200) });
        }
      }
      return json({ ok: true, service: "class-schedule-relay", storage: "d1", time: Date.now() });
    }

    if (seg.length === 1 && seg[0] === "register" && method === "POST") {
      return await register(request, env);
    }
    // ---- 3.0.0 班级 / 教师 / 家长 ----
    if (seg[0] === "class" && seg.length === 2 && seg[1] === "register" && method === "POST") {
      return await registerClass(request, env);
    }
    if (seg[0] === "class" && seg.length === 2 && seg[1] === "roster" && method === "PUT") {
      return await uploadRoster(request, env);
    }
    if (seg[0] === "teacher" && seg[1] === "inbox") {
      if (seg.length === 2 && method === "GET") return await teacherInbox(request, env);
      if (seg.length === 4 && seg[3] === "decide" && method === "POST") {
        return await decideTeacherRequest(request, env, seg[2]);
      }
    }
    if (seg[0] === "parent" && seg.length === 2 && seg[1] === "login" && method === "POST") {
      return await parentLogin(request, env);
    }
    if (seg[0] === "parent" && seg.length === 2 && seg[1] === "me" && method === "GET") {
      return await parentMe(request, env);
    }
    if (seg[0] === "class" && seg.length >= 2) {
      const classId = seg[1];
      if (seg.length === 2 && method === "GET") {
        return await classLookup(env, classId);
      }
      if (seg.length === 3 && seg[2] === "join" && method === "POST") {
        return await teacherJoin(request, env, classId);
      }
      if (seg.length === 3 && seg[2] === "me" && method === "GET") {
        return await classMe(request, env, classId);
      }
      if (seg.length === 3 && seg[2] === "subject" && method === "POST") {
        return await setSubject(request, env, classId);
      }
      if (seg[2] === "parents") {
        if (seg.length === 3 && method === "GET") return await listParents(request, env, classId);
        if (seg.length === 3 && method === "POST") return await createParents(request, env, classId);
        if (seg.length === 4 && method === "DELETE") {
          return await deleteParent(request, env, classId, seg[3]);
        }
        if (seg.length === 5 && seg[4] === "unbind" && method === "POST") {
          return await unbindParent(request, env, classId, seg[3]);
        }
      }
      if (seg[2] === "teachers" && seg.length === 5 && seg[4] === "subject" && method === "POST") {
        return await setTeacherSubject(request, env, classId, seg[3]);
      }
      if (seg[2] === "teachers" && seg.length === 4 && method === "DELETE") {
        return await removeTeacher(request, env, classId, seg[3]);
      }
    }
    if (seg[0] === "bind" && seg.length === 1 && method === "POST") {
      return await createBind(request, env);
    }
    if (seg[0] === "bind" && seg.length === 3 && method === "GET") {
      return await bindStatus(request, env, seg[1], seg[2]);
    }
    if (seg[0] === "pair" && seg[1] === "inbox") {
      if (seg.length === 2 && method === "GET") return await phoneInbox(request, env);
      if (seg.length === 4 && seg[3] === "decide" && method === "POST") {
        return await decideBind(request, env, seg[2]);
      }
    }
    if (seg[0] === "pc" && seg.length >= 3) {
      const pcId = seg[1];
      if (seg[2] === "phones" && seg.length === 3 && method === "GET") {
        return await listPhones(request, env, pcId);
      }
      if (seg[2] === "phones" && seg.length === 4 && method === "DELETE") {
        return await revokePhone(request, env, pcId, seg[3]);
      }
      if (seg[2] === "pub" && seg.length === 3) {
        if (method === "POST") return await savePcPub(request, env, pcId);
        if (method === "GET") return await pcInfo(request, env, pcId);
      }
      if (seg[2] === "subscribe" && seg.length === 3 && method === "POST") {
        return await subscribe(request, env, pcId);
      }
      if (seg[2] === "snapshot" && seg.length === 4 && method === "PUT") {
        return await putSnapshot(request, env, pcId, seg[3]);
      }
      if (seg[2] === "snapshot" && seg.length === 3 && method === "GET") {
        return await getSnapshot(request, env, pcId);
      }
      if (seg[2] === "stream" && seg.length === 3 && method === "GET") {
        return await streamSnapshot(request, env, pcId);
      }
      if (seg[2] === "actions" && seg.length === 3) {
        if (method === "POST") return await postAction(request, env, pcId);
        if (method === "GET") return await listActions(request, env, pcId);
      }
      if (seg[2] === "actions" && seg.length === 4 && method === "DELETE") {
        return await deleteAction(request, env, pcId, seg[3]);
      }
    }
    return fail("接口不存在", 404);
  } catch (err) {
    console.error("[api]", err);
    return fail("服务器内部错误", 500);
  }
}
