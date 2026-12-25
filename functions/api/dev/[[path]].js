// Cloudflare Pages Function：第三方插件开发者中心 API
// 账号：手机号 + 短信验证码绑定、实名信息（人工核验）、登录态 httpOnly Cookie
// 投稿：应用端、最低支持版本、开源（含许可证）/闭源、当前版本、关键词等
// 所有投稿默认 pending，管理员通过 /api/dev/admin/plugins/:id 审核后才会上架
//
// 路由：
//   GET  /api/dev/config
//   POST /api/dev/send-code
//   POST /api/dev/register
//   POST /api/dev/login
//   POST /api/dev/logout
//   GET  /api/dev/me
//   POST /api/dev/profile            修改昵称 / 实名资料
//   POST /api/dev/password
//   POST /api/dev/account/delete
//   POST /api/dev/plugins            新投稿
//   PUT  /api/dev/plugins/:id        修改待审/被驳回的投稿
//   DELETE /api/dev/plugins/:id      撤回投稿 / 自行下架
//   GET  /api/dev/admin/accounts     开发者账号列表（管理）
//   POST /api/dev/admin/accounts/:id 审核开发者 / 手机号核验（管理）
//   GET  /api/dev/admin/plugins      插件投稿列表（管理）
//   POST /api/dev/admin/plugins/:id  插件审核 / 下架（管理）

import {
  json, fail, readJson,
  dbGet, dbSet, dbDelete, dbList,
  rateLimit, sha256Hex, hashPassword, newSalt, safeEqual,
  normalizePhone, validPhone, maskPhone, validIdCard, isSemver, isHttpsUrl,
  createSession, getSession, destroySession, destroyAccountSessions,
  sessionCookie, clearSessionCookie, requireAdmin, sameOrigin,
  PLATFORMS, LICENSES, CATEGORIES,
} from "../../_lib/store.js";

const PLATFORM_IDS = PLATFORMS.map((p) => p.id);
const RESERVED_SLUGS = new Set([
  "admin", "api", "new", "edit", "index", "market", "submit", "packages",
  "plugin", "plugins", "static", "assets", "app", "parent", "download",
]);
const MAX_PLUGINS_PER_ACCOUNT = 20;

function configView(env) {
  return {
    sms: !!env.SMS_GATEWAY_URL,
    platforms: PLATFORMS,
    licenses: LICENSES,
    categories: CATEGORIES,
  };
}

function accountView(acc) {
  return {
    id: acc.id,
    nickname: acc.nickname,
    phone: maskPhone(acc.phone),
    phoneVerified: !!acc.phoneVerified,
    realName: acc.realName || "",
    idNoMasked: acc.idNoMasked || "",
    status: acc.status,
    createdAt: acc.createdAt || 0,
    verifiedAt: acc.verifiedAt || null,
    rejectReason: acc.rejectReason || "",
  };
}

function adminAccountView(acc) {
  return {
    ...accountView(acc),
    phone: acc.phone,
    status: acc.status,
    idNoMasked: acc.idNoMasked || "",
    idNoLast4: acc.idNoLast4 || "",
  };
}

function pluginView(plugin) {
  return {
    id: plugin.id,
    slug: plugin.slug,
    name: plugin.name,
    summary: plugin.summary,
    description: plugin.description || "",
    platforms: plugin.platforms || [],
    min_app_version: plugin.min_app_version,
    open_source: !!plugin.open_source,
    license: plugin.license || "",
    version: plugin.version,
    tags: plugin.tags || [],
    category: plugin.category || "其他",
    homepage: plugin.homepage || "",
    repo_url: plugin.repo_url || "",
    download_url: plugin.download_url,
    sha256: plugin.sha256,
    size: Number(plugin.size) || 0,
    changelog: plugin.changelog || "",
    api_version: Number(plugin.api_version) || 1,
    status: plugin.status,
    reviewNote: plugin.reviewNote || "",
    createdAt: plugin.createdAt || 0,
    updatedAt: plugin.updatedAt || 0,
    approvedAt: plugin.approvedAt || null,
  };
}

function adminPluginView(plugin) {
  return { ...pluginView(plugin), ownerId: plugin.ownerId, ownerNickname: plugin.ownerNickname || "" };
}

function passwordError(password) {
  const text = String(password || "");
  if (text.length < 8 || text.length > 64) return "密码长度需为 8–64 位";
  if (!/[A-Za-z]/.test(text) || !/\d/.test(text)) return "密码需同时包含字母和数字";
  return "";
}

function cleanText(value, min, max) {
  const text = String(value == null ? "" : value).trim();
  if (text.length < min || text.length > max) return "";
  return text;
}

async function findAccountByPhone(env, phone) {
  const id = await dbGet(env, `dev/phone/${phone}`);
  if (!id) return null;
  return await dbGet(env, `dev/acct/${id}`);
}

async function pluginsOf(env, ownerId) {
  const keys = await dbList(env, "dev/plugin/");
  const rows = await Promise.all(keys.map((key) => dbGet(env, key)));
  return rows
    .filter((row) => row && row.ownerId === ownerId)
    .sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0));
}

// 插件 ID 归属校验：已被其他开发者占用的 slug 不允许重复投稿或上架
async function slugConflict(env, slug, ownerId) {
  const keys = await dbList(env, "dev/plugin/");
  const rows = await Promise.all(keys.map((key) => dbGet(env, key)));
  return rows.find((item) => item && item.slug === slug && item.ownerId !== ownerId
    && ["pending", "approved", "offline"].includes(item.status)) || null;
}

async function baseMarketIds(env, request) {
  const ids = new Set();
  try {
    if (!env.ASSETS) return ids;
    const url = new URL("/plugins/market.json", request.url);
    const res = await env.ASSETS.fetch(new Request(url.toString(), { headers: { "cache-control": "no-store" } }));
    if (res.ok) {
      const data = await res.json();
      (data.plugins || []).forEach((item) => item && item.id && ids.add(String(item.id)));
    }
  } catch {
    // 读不到静态清单时忽略，后续还有数据库内的重名校验
  }
  return ids;
}

// ---------------- 账号 ----------------
async function sendCode(request, env) {
  const limited = await rateLimit(env, request, "dev-otp", 10, 3600 * 1000);
  if (!limited.ok) return fail(`验证码请求过于频繁，请 ${limited.retryAfter} 秒后再试`, 429);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const phone = normalizePhone(body.phone);
  if (!validPhone(phone)) return fail("请输入正确的 11 位手机号");

  const existing = await findAccountByPhone(env, phone);
  if (existing) return fail("该手机号已注册，请直接登录");

  const previous = await dbGet(env, `dev/otp/${phone}`);
  const now = Date.now();
  if (previous && now - (previous.sentAt || 0) < 60 * 1000) {
    return fail(`请 ${Math.ceil((60 * 1000 - (now - previous.sentAt)) / 1000)} 秒后再获取验证码`, 429);
  }

  if (!env.SMS_GATEWAY_URL) {
    return json({
      ok: true,
      mode: "manual",
      message: "本站暂未接入短信网关：注册后请联系站长人工核验手机号，核验通过即可投稿。",
    });
  }

  const code = String(100000 + (crypto.getRandomValues(new Uint32Array(1))[0] % 900000));
  const headers = { "content-type": "application/json; charset=utf-8" };
  if (env.SMS_GATEWAY_TOKEN) headers.authorization = `Bearer ${env.SMS_GATEWAY_TOKEN}`;
  let sent = false;
  try {
    const res = await fetch(env.SMS_GATEWAY_URL, {
      method: "POST",
      headers,
      body: JSON.stringify({ phone, code, scene: "plugin-developer", ttl: 600 }),
    });
    sent = res.ok;
  } catch {
    sent = false;
  }
  if (!sent) return fail("短信发送失败，请稍后再试或联系站长", 502);

  await dbSet(env, `dev/otp/${phone}`, {
    codeHash: await sha256Hex(`otp:${phone}:${code}`),
    sentAt: now,
    expiresAt: now + 10 * 60 * 1000,
    attempts: 0,
  });
  return json({ ok: true, mode: "sms", ttl: 600 });
}

async function register(request, env) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const limited = await rateLimit(env, request, "dev-reg", 20, 3600 * 1000);
  if (!limited.ok) return fail(`注册过于频繁，请 ${limited.retryAfter} 秒后再试`, 429);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  if (body.agree !== true) return fail("请先阅读并同意《开发者入驻与插件投放协议》");

  const phone = normalizePhone(body.phone);
  if (!validPhone(phone)) return fail("请输入正确的 11 位手机号");
  const nickname = cleanText(body.nickname, 2, 20);
  if (!nickname) return fail("开发者昵称需为 2–20 个字（对外展示）");
  const realName = cleanText(body.realName, 2, 30);
  if (!realName) return fail("请填写真实姓名（仅用于实名核验）");
  const idNo = String(body.idNo || "").trim().toUpperCase();
  if (!validIdCard(idNo)) return fail("身份证号格式或校验位不正确");
  const pwdError = passwordError(body.password);
  if (pwdError) return fail(pwdError);

  if (await dbGet(env, `dev/phone/${phone}`)) return fail("该手机号已注册，请直接登录");

  let phoneVerified = false;
  if (env.SMS_GATEWAY_URL) {
    const code = String(body.code || "").trim();
    if (!/^\d{6}$/.test(code)) return fail("请输入 6 位短信验证码");
    const otp = await dbGet(env, `dev/otp/${phone}`);
    if (!otp || otp.expiresAt < Date.now()) return fail("验证码已过期，请重新获取");
    if ((otp.attempts || 0) >= 5) return fail("验证码错误次数过多，请重新获取");
    const ok = safeEqual(otp.codeHash, await sha256Hex(`otp:${phone}:${code}`));
    if (!ok) {
      await dbSet(env, `dev/otp/${phone}`, { ...otp, attempts: (otp.attempts || 0) + 1 });
      return fail("验证码不正确");
    }
    phoneVerified = true;
    await dbDelete(env, `dev/otp/${phone}`);
  }

  const salt = newSalt();
  const now = Date.now();
  const account = {
    id: crypto.randomUUID(),
    phone,
    nickname,
    realName,
    idNoMasked: `${idNo.slice(0, 3)}${"*".repeat(11)}${idNo.slice(-4)}`,
    idNoLast4: idNo.slice(-4),
    idNoHash: await sha256Hex(`cs-dev-id:${idNo}`),
    phoneVerified,
    status: phoneVerified ? "pending" : "pending_phone",
    passwordSalt: salt,
    passwordHash: await hashPassword(body.password, salt),
    agreedAt: now,
    createdAt: now,
    ua: String(request.headers.get("user-agent") || "").slice(0, 200),
  };
  await dbSet(env, `dev/acct/${account.id}`, account);
  await dbSet(env, `dev/phone/${phone}`, account.id);

  const session = await createSession(env, account.id, request);
  return json(
    { ok: true, account: accountView(account), config: configView(env) },
    200,
    { "set-cookie": sessionCookie(session.token, request, session.maxAge) }
  );
}

async function login(request, env) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const limited = await rateLimit(env, request, "dev-login", 20, 10 * 60 * 1000);
  if (!limited.ok) return fail(`尝试过于频繁，请 ${limited.retryAfter} 秒后再试`, 429);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const phone = normalizePhone(body.phone);
  const password = String(body.password || "");
  if (!validPhone(phone) || !password) return fail("请输入手机号和密码");

  const account = await findAccountByPhone(env, phone);
  const digest = account ? await hashPassword(password, account.passwordSalt) : "";
  if (!account || !safeEqual(digest, account.passwordHash)) return fail("手机号或密码不正确", 401);
  if (account.status === "suspended") return fail("账号已被暂停，请联系管理员", 403);

  const session = await createSession(env, account.id, request);
  return json(
    { ok: true, account: accountView(account), config: configView(env) },
    200,
    { "set-cookie": sessionCookie(session.token, request, session.maxAge) }
  );
}

async function logout(request, env) {
  await destroySession(request, env);
  return json({ ok: true }, 200, { "set-cookie": clearSessionCookie() });
}

async function me(request, env) {
  const session = await getSession(request, env);
  if (!session) return fail("未登录", 401);
  const plugins = await pluginsOf(env, session.account.id);
  return json({
    ok: true,
    account: accountView(session.account),
    plugins: plugins.map(pluginView),
    config: configView(env),
  });
}

async function updateProfile(request, env) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const session = await getSession(request, env);
  if (!session) return fail("未登录", 401);
  if (!["pending_phone", "pending", "rejected"].includes(session.account.status)) {
    return fail("实名已通过审核，如需修改资料请联系管理员", 409);
  }
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const account = session.account;
  const nickname = cleanText(body.nickname, 2, 20);
  if (!nickname) return fail("开发者昵称需为 2–20 个字");
  const realName = cleanText(body.realName, 2, 30);
  if (!realName) return fail("请填写真实姓名");
  const idNo = String(body.idNo || "").trim().toUpperCase();
  if (!validIdCard(idNo)) return fail("身份证号格式或校验位不正确");

  account.nickname = nickname;
  account.realName = realName;
  account.idNoMasked = `${idNo.slice(0, 3)}${"*".repeat(11)}${idNo.slice(-4)}`;
  account.idNoLast4 = idNo.slice(-4);
  account.idNoHash = await sha256Hex(`cs-dev-id:${idNo}`);
  account.status = account.phoneVerified ? "pending" : "pending_phone";
  account.rejectReason = "";
  account.updatedAt = Date.now();
  await dbSet(env, `dev/acct/${account.id}`, account);
  return json({ ok: true, account: accountView(account) });
}

async function changePassword(request, env) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const session = await getSession(request, env);
  if (!session) return fail("未登录", 401);
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const oldPassword = String(body.oldPassword || "");
  const newPassword = String(body.newPassword || "");
  const digest = await hashPassword(oldPassword, session.account.passwordSalt);
  if (!safeEqual(digest, session.account.passwordHash)) return fail("原密码不正确", 401);
  const pwdError = passwordError(newPassword);
  if (pwdError) return fail(pwdError);

  const account = session.account;
  account.passwordSalt = newSalt();
  account.passwordHash = await hashPassword(newPassword, account.passwordSalt);
  account.updatedAt = Date.now();
  await dbSet(env, `dev/acct/${account.id}`, account);
  await destroyAccountSessions(env, account.id);

  const fresh = await createSession(env, account.id, request);
  return json({ ok: true }, 200, { "set-cookie": sessionCookie(fresh.token, request, fresh.maxAge) });
}

async function deleteAccount(request, env) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const session = await getSession(request, env);
  if (!session) return fail("未登录", 401);
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const digest = await hashPassword(String(body.password || ""), session.account.passwordSalt);
  if (!safeEqual(digest, session.account.passwordHash)) return fail("密码不正确", 401);

  const account = session.account;
  const plugins = await pluginsOf(env, account.id);
  for (const plugin of plugins) await dbDelete(env, `dev/plugin/${plugin.id}`);
  await destroyAccountSessions(env, account.id);
  await dbDelete(env, `dev/phone/${account.phone}`);
  await dbDelete(env, `dev/acct/${account.id}`);
  return json({ ok: true }, 200, { "set-cookie": clearSessionCookie() });
}

// ---------------- 投稿 ----------------
function normalizeTags(value) {
  const arr = Array.isArray(value) ? value : String(value || "").split(/[,，、\s]+/);
  const tags = [];
  for (const raw of arr) {
    const tag = String(raw || "").trim();
    if (!tag) continue;
    if (tag.length > 16) return { error: "单个关键词最多 16 个字" };
    if (!tags.includes(tag)) tags.push(tag);
  }
  if (!tags.length) return { error: "请填写至少 1 个关键词（便于搜索）" };
  if (tags.length > 8) return { error: "关键词最多 8 个" };
  return { tags };
}

function normalizePlatforms(value) {
  const arr = Array.isArray(value) ? value : value ? [value] : [];
  const list = [];
  for (const raw of arr) {
    const id = String(raw || "").trim();
    if (!PLATFORM_IDS.includes(id)) return { error: "应用端取值不合法" };
    if (!list.includes(id)) list.push(id);
  }
  if (!list.length) return { error: "请选择至少一个应用端" };
  const androidOnly = list.every((p) => p.startsWith("android_"));
  const desktop = list.some((p) => p === "windows" || p === "web");
  if (!androidOnly && desktop && list.some((p) => p.startsWith("android_"))) {
    return { error: "安卓端与电脑端/网页端请分开投稿" };
  }
  return { platforms: list, androidOnly, desktop };
}

async function buildPlugin(body, env, request) {
  const slug = String(body.slug || "").trim().toLowerCase();
  if (!/^[a-z][a-z0-9_-]{2,31}$/.test(slug)) {
    return { error: "插件 ID 需为 3–32 位小写字母开头，仅含小写字母、数字、下划线或短横线" };
  }
  if (RESERVED_SLUGS.has(slug)) return { error: "该插件 ID 为系统保留，请更换" };

  const name = cleanText(body.name, 2, 40);
  if (!name) return { error: "插件名称需为 2–40 个字" };
  const summary = cleanText(body.summary, 5, 120);
  if (!summary) return { error: "一句话简介需为 5–120 个字" };
  const description = String(body.description || "").trim().slice(0, 2000);

  const normalized = normalizePlatforms(body.platforms);
  if (normalized.error) return { error: normalized.error };

  if (!isSemver(body.version)) return { error: "插件当前版本需为 x.y.z 格式" };
  if (!isSemver(body.min_app_version)) return { error: "最低支持版本需为 x.y.z 格式" };

  const category = String(body.category || "其他").trim();
  if (!CATEGORIES.includes(category)) return { error: "插件分类不合法" };

  const openSource = body.open_source === true;
  const license = String(body.license || "").trim();
  const repoUrl = String(body.repo_url || "").trim();
  if (openSource) {
    if (!LICENSES.includes(license)) return { error: "开源插件请选择许可证" };
    if (!isHttpsUrl(repoUrl)) return { error: "开源插件需填写可访问的源码仓库地址（https）" };
  } else {
    if (license) return { error: "闭源插件无需选择许可证" };
    if (repoUrl && !isHttpsUrl(repoUrl)) return { error: "项目地址需为 https 链接" };
  }

  const homepage = String(body.homepage || "").trim();
  if (homepage && !isHttpsUrl(homepage)) return { error: "项目主页需为 https 链接" };

  const downloadUrl = String(body.download_url || "").trim();
  if (!isHttpsUrl(downloadUrl)) return { error: "安装包下载地址需为 https 链接" };
  let pathname = "";
  try {
    pathname = new URL(downloadUrl).pathname.toLowerCase();
  } catch {
    return { error: "安装包下载地址不合法" };
  }
  const isApk = pathname.endsWith(".apk");
  const isZip = pathname.endsWith(".zip");
  if (!isApk && !isZip) return { error: "安装包需为 .zip（电脑端/网页端）或 .apk（安卓端）" };
  if (normalized.androidOnly && !isApk) return { error: "安卓端插件请提供 .apk 安装包" };
  if (!normalized.androidOnly && !isZip) return { error: "电脑端/网页端插件请提供 .zip 安装包" };

  const sha256 = String(body.sha256 || "").trim().toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(sha256)) return { error: "请填写安装包的 sha256（64 位十六进制）" };

  const tagResult = normalizeTags(body.tags);
  if (tagResult.error) return { error: tagResult.error };

  let size = Number(body.size);
  if (!Number.isFinite(size) || size < 0 || size > 200 * 1024 * 1024) size = 0;

  let apiVersion = Number(body.api_version);
  if (!Number.isInteger(apiVersion) || apiVersion < 1 || apiVersion > 9) apiVersion = 1;

  const marketIds = await baseMarketIds(env, request);
  if (marketIds.has(slug)) return { error: "该插件 ID 与市场已有插件重名，请更换" };

  return {
    plugin: {
      slug,
      name,
      summary,
      description,
      platforms: normalized.platforms,
      min_app_version: String(body.min_app_version).trim(),
      open_source: openSource,
      license: openSource ? license : "",
      repo_url: repoUrl,
      version: String(body.version).trim(),
      tags: tagResult.tags,
      category,
      homepage,
      download_url: downloadUrl,
      sha256,
      size: Math.round(size),
      changelog: String(body.changelog || "").trim().slice(0, 1000),
      api_version: apiVersion,
    },
  };
}

async function createPlugin(request, env) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const session = await getSession(request, env);
  if (!session) return fail("请先登录开发者账号", 401);
  const account = session.account;
  if (account.status !== "verified") {
    return fail("请先完成手机号绑定与实名认证，审核通过后才能投稿", 403);
  }
  const limited = await rateLimit(env, request, "dev-submit", 60, 24 * 3600 * 1000);
  if (!limited.ok) return fail(`今日投稿次数过多，请 ${limited.retryAfter} 秒后再试`, 429);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const built = await buildPlugin(body, env, request);
  if (built.error) return fail(built.error);

  if (await slugConflict(env, built.plugin.slug, account.id)) {
    return fail("该插件 ID 已被其他开发者占用，请更换", 409);
  }

  const owned = await pluginsOf(env, account.id);
  if (owned.length >= MAX_PLUGINS_PER_ACCOUNT) return fail("投稿数量已达上限，请先撤回旧投稿", 409);

  const conflict = owned.find((item) => item.slug === built.plugin.slug && ["pending", "approved"].includes(item.status));
  if (conflict) return fail("该插件 ID 已有待审或已上架版本，请直接提交新版本", 409);

  const now = Date.now();
  const plugin = {
    ...built.plugin,
    id: crypto.randomUUID(),
    ownerId: account.id,
    ownerNickname: account.nickname,
    status: "pending",
    reviewNote: "",
    history: [{ at: now, action: "submit", note: "", by: "developer" }],
    createdAt: now,
    updatedAt: now,
  };
  await dbSet(env, `dev/plugin/${plugin.id}`, plugin);
  return json({ ok: true, plugin: pluginView(plugin) });
}

async function updatePlugin(request, env, id) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const session = await getSession(request, env);
  if (!session) return fail("请先登录开发者账号", 401);
  const plugin = await dbGet(env, `dev/plugin/${id}`);
  if (!plugin || plugin.ownerId !== session.account.id) return fail("投稿不存在", 404);
  if (!["pending", "rejected"].includes(plugin.status)) {
    return fail("当前状态不可修改，请提交新版本", 409);
  }
  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");
  const built = await buildPlugin(body, env, request);
  if (built.error) return fail(built.error);

  if (await slugConflict(env, built.plugin.slug, session.account.id)) {
    return fail("该插件 ID 已被其他开发者占用，请更换", 409);
  }

  const now = Date.now();
  const updated = {
    ...plugin,
    ...built.plugin,
    ownerNickname: session.account.nickname,
    status: "pending",
    reviewNote: "",
    updatedAt: now,
    history: [...(plugin.history || []), { at: now, action: "resubmit", note: "", by: "developer" }].slice(-20),
  };
  await dbSet(env, `dev/plugin/${id}`, updated);
  return json({ ok: true, plugin: pluginView(updated) });
}

async function withdrawPlugin(request, env, id) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const session = await getSession(request, env);
  if (!session) return fail("请先登录开发者账号", 401);
  const plugin = await dbGet(env, `dev/plugin/${id}`);
  if (!plugin || plugin.ownerId !== session.account.id) return fail("投稿不存在", 404);
  if (["withdrawn", "superseded"].includes(plugin.status)) return fail("该投稿已失效", 409);

  const now = Date.now();
  plugin.status = "withdrawn";
  plugin.reviewNote = "";
  plugin.updatedAt = now;
  plugin.history = [...(plugin.history || []), { at: now, action: "withdraw", note: "", by: "developer" }].slice(-20);
  await dbSet(env, `dev/plugin/${id}`, plugin);
  return json({ ok: true, plugin: pluginView(plugin) });
}

// ---------------- 管理端 ----------------
async function adminAccounts(request, env) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  const url = new URL(request.url);
  const status = url.searchParams.get("status") || "open";
  const keys = await dbList(env, "dev/acct/");
  const accounts = (await Promise.all(keys.map((key) => dbGet(env, key))))
    .filter(Boolean)
    .filter((acc) => {
      if (status === "all") return true;
      if (status === "open") return ["pending", "pending_phone"].includes(acc.status);
      return acc.status === status;
    })
    .sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0))
    .slice(0, 200)
    .map(adminAccountView);
  return json({ ok: true, count: accounts.length, accounts });
}

async function adminAccountReview(request, env, id) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const account = await dbGet(env, `dev/acct/${id}`);
  if (!account) return fail("账号不存在", 404);
  const body = (await readJson(request)) || {};
  const action = String(body.action || "");
  const reason = String(body.reason || "").trim().slice(0, 200);
  const now = Date.now();

  if (action === "verify_phone") {
    account.phoneVerified = true;
    if (account.status === "pending_phone") account.status = "pending";
  } else if (action === "approve") {
    account.phoneVerified = true;
    account.status = "verified";
    account.verifiedAt = now;
    account.rejectReason = "";
  } else if (action === "reject") {
    account.status = "rejected";
    account.rejectReason = reason || "实名资料未通过核验，请核对后重新提交";
  } else if (action === "suspend") {
    account.status = "suspended";
    account.rejectReason = reason;
  } else if (action === "restore") {
    account.status = account.status === "suspended" || account.status === "rejected"
      ? (account.phoneVerified ? "pending" : "pending_phone")
      : account.status;
  } else {
    return fail("未知操作");
  }
  account.updatedAt = now;
  await dbSet(env, `dev/acct/${id}`, account);
  return json({ ok: true, account: adminAccountView(account) });
}

async function adminPlugins(request, env) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  const status = new URL(request.url).searchParams.get("status") || "pending";
  const keys = await dbList(env, "dev/plugin/");
  const plugins = (await Promise.all(keys.map((key) => dbGet(env, key))))
    .filter(Boolean)
    .filter((item) => status === "all" || item.status === status)
    .sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0))
    .slice(0, 300)
    .map(adminPluginView);
  return json({ ok: true, count: plugins.length, plugins });
}

async function adminPluginReview(request, env, id) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const plugin = await dbGet(env, `dev/plugin/${id}`);
  if (!plugin) return fail("投稿不存在", 404);
  const body = (await readJson(request)) || {};
  const action = String(body.action || "");
  const reason = String(body.reason || "").trim().slice(0, 200);
  const now = Date.now();

  if (action === "approve") {
    const owner = await dbGet(env, `dev/acct/${plugin.ownerId}`);
    if (!owner || owner.status !== "verified") return fail("开发者尚未通过实名认证，不能上架", 409);
    if (await slugConflict(env, plugin.slug, plugin.ownerId)) {
      return fail("该插件 ID 已被其他开发者占用，无法上架", 409);
    }
    const keys = await dbList(env, "dev/plugin/");
    for (const key of keys) {
      const other = await dbGet(env, key);
      if (!other || other.id === plugin.id) continue;
      if (other.slug === plugin.slug && other.status === "approved") {
        other.status = "superseded";
        other.updatedAt = now;
        other.history = [...(other.history || []), { at: now, action: "superseded", note: `由 v${plugin.version} 替代`, by: "admin" }].slice(-20);
        await dbSet(env, key, other);
      }
    }
    plugin.status = "approved";
    plugin.approvedAt = now;
    plugin.reviewNote = reason;
    plugin.ownerNickname = owner.nickname;
    plugin.history = [...(plugin.history || []), { at: now, action: "approve", note: reason, by: "admin" }].slice(-20);
  } else if (action === "reject") {
    plugin.status = "rejected";
    plugin.reviewNote = reason || "资料不完整或不符合插件规范，请修改后重新提交";
    plugin.history = [...(plugin.history || []), { at: now, action: "reject", note: plugin.reviewNote, by: "admin" }].slice(-20);
  } else if (action === "offline") {
    plugin.status = "offline";
    plugin.reviewNote = reason || "管理员下架";
    plugin.history = [...(plugin.history || []), { at: now, action: "offline", note: plugin.reviewNote, by: "admin" }].slice(-20);
  } else {
    return fail("未知操作");
  }
  plugin.updatedAt = now;
  await dbSet(env, `dev/plugin/${id}`, plugin);
  return json({ ok: true, plugin: adminPluginView(plugin) });
}

// ---------------- 路由 ----------------
export async function onRequest(context) {
  const { request, env, params } = context;
  if (!env.RELAY_DB) return fail("存储未配置（缺少 RELAY_DB 绑定）", 503);

  const seg = Array.isArray(params.path) ? params.path : params.path ? [params.path] : [];
  const method = request.method.toUpperCase();

  if (seg.length === 0) return fail("接口不存在", 404);
  const head = seg[0];

  if (head === "config" && method === "GET") return json({ ok: true, ...configView(env) });
  if (head === "send-code" && method === "POST") return sendCode(request, env);
  if (head === "register" && method === "POST") return register(request, env);
  if (head === "login" && method === "POST") return login(request, env);
  if (head === "logout" && method === "POST") return logout(request, env);
  if (head === "me" && method === "GET") return me(request, env);
  if (head === "profile" && method === "POST") return updateProfile(request, env);
  if (head === "password" && method === "POST") return changePassword(request, env);
  if (head === "account" && seg[1] === "delete" && method === "POST") return deleteAccount(request, env);

  if (head === "plugins") {
    if (seg.length === 1 && method === "POST") return createPlugin(request, env);
    if (seg.length === 2 && method === "PUT") return updatePlugin(request, env, seg[1]);
    if (seg.length === 2 && method === "DELETE") return withdrawPlugin(request, env, seg[1]);
  }

  if (head === "admin") {
    if (seg[1] === "accounts") {
      if (seg.length === 2 && method === "GET") return adminAccounts(request, env);
      if (seg.length === 3 && method === "POST") return adminAccountReview(request, env, seg[2]);
    }
    if (seg[1] === "plugins") {
      if (seg.length === 2 && method === "GET") return adminPlugins(request, env);
      if (seg.length === 3 && method === "POST") return adminPluginReview(request, env, seg[2]);
    }
  }

  return fail("接口不存在", 404);
}
