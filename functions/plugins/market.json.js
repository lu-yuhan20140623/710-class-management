// Cloudflare Pages Function：/plugins/market.json
// 原始静态清单（官网/plugins/market.json）保持不变，这里把审核通过的第三方插件合并进去，
// 使官网插件市场、电脑端与安卓端都无需改地址即可看到第三方插件。
// 合并规则：静态清单优先；同一插件 ID 仅保留最新审核通过的版本；数据库不可用时直接回退静态清单。

import { dbList, dbGet, toMarketItem } from "../_lib/store.js";

const FALLBACK_URLS = [
  "https://gitee.com/lu-yuhan20140623/710/raw/master/"
    + encodeURIComponent("官网") + "/plugins/market.json",
  "https://raw.githubusercontent.com/lu-yuhan20140623/710-class-management/"
    + "main/" + encodeURIComponent("官网") + "/plugins/market.json",
];

function respond(data) {
  return new Response(JSON.stringify(data), {
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "public, max-age=60",
    },
  });
}

async function loadBase(env, request) {
  try {
    if (env.ASSETS) {
      const url = new URL("/plugins/market.json", request.url);
      const res = await env.ASSETS.fetch(new Request(url.toString(), {
        headers: { "cache-control": "no-store" },
      }));
      if (res.ok) return await res.json();
    }
  } catch {
    // 继续走远端兜底
  }
  for (const url of FALLBACK_URLS) {
    try {
      const res = await fetch(url, {
        headers: { "user-agent": "class-schedule-site", "cache-control": "no-cache" },
      });
      if (res.ok) return await res.json();
    } catch {
      // 忽略，继续下一个地址
    }
  }
  return { schema: 1, plugins: [] };
}

async function approvedPlugins(env) {
  if (!env.RELAY_DB) return [];
  const keys = await dbList(env, "dev/plugin/");
  const rows = (await Promise.all(keys.map((key) => dbGet(env, key)))).filter(Boolean);
  const latest = new Map();
  for (const plugin of rows) {
    if (!plugin || plugin.status !== "approved" || !plugin.slug) continue;
    const previous = latest.get(plugin.slug);
    if (!previous || (plugin.approvedAt || 0) >= (previous.approvedAt || 0)) {
      latest.set(plugin.slug, plugin);
    }
  }
  return [...latest.values()]
    .map(toMarketItem)
    .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
}

export async function onRequest(context) {
  const { request, env } = context;
  const base = await loadBase(env, request);

  let thirdParty = [];
  try {
    thirdParty = await approvedPlugins(env);
  } catch {
    thirdParty = [];
  }

  const plugins = Array.isArray(base.plugins) ? base.plugins.slice() : [];
  const existing = new Set(plugins.map((item) => String(item && item.id ? item.id : "")));
  for (const item of thirdParty) {
    if (existing.has(item.id)) continue;
    existing.add(item.id);
    plugins.push(item);
  }

  return respond({
    ...base,
    schema: base.schema || 1,
    updated_at: base.updated_at || "",
    third_party_count: plugins.length - (Array.isArray(base.plugins) ? base.plugins.length : 0),
    plugins,
  });
}
