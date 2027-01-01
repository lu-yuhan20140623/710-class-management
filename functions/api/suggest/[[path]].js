// Cloudflare Pages Function：产品建议 API
// 与 Bug 反馈分开：这里是“对产品的建议”，公开列表展示处理状态，联系方式仅管理员可见。
//
//   POST   /api/suggest                提交建议（公开）
//   GET    /api/suggest                公开建议列表（隐去联系方式）
//   GET    /api/suggest?all=1          管理员查看全部（含联系方式）
//   POST   /api/suggest/:id/status     管理员更新处理状态 / 公开回复
//   DELETE /api/suggest/:id            管理员删除

import {
  json, fail, readJson, dbGet, dbSet, dbDelete, dbList,
  rateLimit, requireAdmin, sameOrigin,
  SUGGEST_STATUSES, SUGGEST_CATEGORIES, SUGGEST_SIDES,
} from "../../_lib/store.js";

const MAX_ITEMS = 300;

function publicView(item) {
  return {
    id: item.id,
    title: item.title,
    content: item.content,
    category: item.category,
    sides: item.sides || [],
    status: item.status,
    reply: item.reply || "",
    author: item.author || "匿名老师",
    createdAt: item.createdAt,
    updatedAt: item.updatedAt || item.createdAt,
  };
}

async function create(request, env) {
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const limited = await rateLimit(env, request, "sug-post", 8, 3600 * 1000);
  if (!limited.ok) return fail(`提交过于频繁，请 ${limited.retryAfter} 秒后再试`, 429);

  const body = await readJson(request);
  if (!body) return fail("请求体不是合法 JSON");

  const content = String(body.content || "").trim();
  if (content.length < 10) return fail("建议内容至少写 10 个字");
  if (content.length > 2000) return fail("建议内容最多 2000 字");

  const category = String(body.category || "").trim();
  if (!SUGGEST_CATEGORIES.includes(category)) return fail("请选择建议类别");

  const sidesRaw = Array.isArray(body.sides) ? body.sides : body.sides ? [body.sides] : [];
  const sides = [...new Set(sidesRaw.map((s) => String(s).trim()).filter((s) => SUGGEST_SIDES.includes(s)))];
  if (!sides.length) return fail("请选择涉及的产品端");

  const author = String(body.author || "").trim().slice(0, 20) || "匿名老师";
  const now = Date.now();
  const item = {
    id: crypto.randomUUID(),
    title: String(body.title || "").trim().slice(0, 80) || content.slice(0, 40),
    content,
    category,
    sides,
    author,
    contact: String(body.contact || "").trim().slice(0, 100),
    status: "pending",
    reply: "",
    ua: String(request.headers.get("user-agent") || "").slice(0, 300),
    createdAt: now,
    updatedAt: now,
  };
  await dbSet(env, `sug/${item.id}`, item);
  return json({ ok: true, id: item.id });
}

async function list(request, env) {
  const url = new URL(request.url);
  const all = url.searchParams.get("all") === "1";
  if (all) {
    const guard = requireAdmin(request, env);
    if (guard.error) return guard.error;
  }
  const keys = await dbList(env, "sug/");
  const items = (await Promise.all(keys.map((key) => dbGet(env, key))))
    .filter(Boolean)
    .sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0))
    .slice(0, MAX_ITEMS);
  return json({
    ok: true,
    count: items.length,
    items: items.map((item) => (all ? { ...publicView(item), contact: item.contact || "" } : publicView(item))),
  });
}

async function setStatus(request, env, id) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const item = await dbGet(env, `sug/${id}`);
  if (!item) return fail("建议不存在", 404);
  const body = (await readJson(request)) || {};
  const status = String(body.status || "");
  if (!SUGGEST_STATUSES.includes(status)) return fail("状态不合法");
  const now = Date.now();
  item.status = status;
  item.reply = String(body.reply || "").trim().slice(0, 300);
  item.updatedAt = now;
  await dbSet(env, `sug/${id}`, item);
  return json({ ok: true, item: publicView(item) });
}

async function remove(request, env, id) {
  const guard = requireAdmin(request, env);
  if (guard.error) return guard.error;
  if (!sameOrigin(request)) return fail("非法来源", 403);
  const key = `sug/${id}`;
  const existing = await dbGet(env, key);
  await dbDelete(env, key);
  return json({ ok: true, id, deleted: !!existing });
}

export async function onRequest(context) {
  const { request, env, params } = context;
  if (!env.RELAY_DB) return fail("存储未配置（缺少 RELAY_DB 绑定）", 503);
  const seg = Array.isArray(params.path) ? params.path : params.path ? [params.path] : [];
  const method = request.method.toUpperCase();

  if (seg.length === 0 && method === "POST") return create(request, env);
  if (seg.length === 0 && method === "GET") return list(request, env);
  if (seg.length === 2 && seg[1] === "status" && method === "POST") return setStatus(request, env, seg[0]);
  if (seg.length === 1 && method === "DELETE") return remove(request, env, seg[0]);

  return fail("接口不存在", 404);
}
