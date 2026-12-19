// 本地开发服务器：不依赖 Netlify CLI，直接跑 functions/api.mjs。
// 存储落在 server/.data/，接口与线上完全一致。
import http from "node:http";
import { fileURLToPath } from "node:url";
import handler from "./netlify/functions/api.mjs";

const PORT = Number(process.env.PORT || 8787);
process.env.STORE_DIR ||= fileURLToPath(new URL("./.data/", import.meta.url));

async function readBody(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  return Buffer.concat(chunks);
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host || `127.0.0.1:${PORT}`}`);
  const body = req.method === "GET" || req.method === "HEAD" ? undefined : await readBody(req);
  const headers = new Headers();
  for (const [key, value] of Object.entries(req.headers)) {
    if (typeof value === "string") headers.set(key, value);
  }

  let response;
  try {
    response = await handler(new Request(url, { method: req.method, headers, body }));
  } catch (err) {
    console.error(err);
    res.writeHead(500, { "content-type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ ok: false, error: "本地服务器异常" }));
    return;
  }

  // SSE 长连接不能等响应结束再回写，必须边读边转发
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("text/event-stream") && response.body) {
    res.writeHead(response.status, Object.fromEntries(response.headers));
    const reader = response.body.getReader();
    // 浏览器断开时取消上游流，触发服务端清理订阅
    res.on("close", () => {
      reader.cancel().catch(() => {});
    });
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        res.write(Buffer.from(value));
      }
    } catch {
      // 客户端提前断开
    }
    res.end();
    return;
  }

  const text = await response.text();
  res.writeHead(response.status, Object.fromEntries(response.headers));
  res.end(text);
});

server.listen(PORT, () => {
  console.log(`API dev server: http://127.0.0.1:${PORT}/api/health`);
});
