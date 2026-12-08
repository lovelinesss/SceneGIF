/**
 * SceneGIF Free AI 1:1 Script Rewrite Relay (Cloudflare Workers)
 *
 * Deployment (2 minutes, 0 cost):
 * 1. Open https://dash.cloudflare.com -> Workers & Pages -> Create Worker -> Paste this file -> Deploy.
 * 2. Go to Worker Settings -> Variables and Secrets:
 *    - Add Secret:  UPSTREAM_API_KEY   = <your free Zhipu or SiliconFlow API key>
 *    - (Optional)   UPSTREAM_BASE_URL  = https://open.bigmodel.cn/api/paas/v4   (default: Zhipu free)
 *                   (or https://api.siliconflow.cn/v1 for SiliconFlow free)
 *    - (Optional)   UPSTREAM_MODEL     = glm-4-flash                            (default: Zhipu free)
 *                   (or Qwen/Qwen2.5-7B-Instruct for SiliconFlow free)
 * 3. Copy your Worker URL (e.g. https://scenegif-ai.yourname.workers.dev)
 *    and set DEFAULT_RELAY_URL in backend/script_rewriter.py.
 */

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization",
};

// Lightweight in-isolate per-IP burst limiter (prevents casual abuse even without KV)
const ipHits = new Map();
const MAX_REQ_PER_10MIN = 25;
const WINDOW_MS = 10 * 60 * 1000;

function checkRateLimit(ip) {
  const now = Date.now();
  const entry = ipHits.get(ip);
  if (!entry || now - entry.start > WINDOW_MS) {
    ipHits.set(ip, { start: now, count: 1 });
    return true;
  }
  if (entry.count >= MAX_REQ_PER_10MIN) return false;
  entry.count += 1;
  return true;
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const url = new URL(request.url);
    if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/health")) {
      return Response.json(
        { ok: true, service: "SceneGIF AI Relay", model: env.UPSTREAM_MODEL || "glm-4-flash" },
        { headers: CORS_HEADERS }
      );
    }

    if (request.method !== "POST") {
      return Response.json({ error: "Method Not Allowed" }, { status: 405, headers: CORS_HEADERS });
    }

    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    if (!checkRateLimit(ip)) {
      return Response.json(
        { error: "请求过于频繁，请稍等几分钟再试" },
        { status: 429, headers: CORS_HEADERS }
      );
    }

    const apiKey = (env.UPSTREAM_API_KEY || "").trim();
    if (!apiKey) {
      return Response.json(
        { error: "Relay server missing UPSTREAM_API_KEY secret" },
        { status: 500, headers: CORS_HEADERS }
      );
    }

    let body;
    try {
      const text = await request.text();
      if (text.length > 350000) {
        return Response.json({ error: "Payload too large" }, { status: 413, headers: CORS_HEADERS });
      }
      body = JSON.parse(text);
    } catch {
      return Response.json({ error: "Invalid JSON body" }, { status: 400, headers: CORS_HEADERS });
    }

    const upstreamBase = (env.UPSTREAM_BASE_URL || "https://open.bigmodel.cn/api/paas/v4").replace(/\/+$/, "");
    const defaultModel = (env.UPSTREAM_MODEL || "glm-4-flash").trim();
    const ALLOWED_MODELS = new Set(["glm-4-flash", "glm-4v-flash", defaultModel]);
    const reqModel = typeof body.model === "string" ? body.model.trim() : "";
    const upstreamModel = ALLOWED_MODELS.has(reqModel) ? reqModel : defaultModel;

    const forwardPayload = {
      model: upstreamModel,
      messages: Array.isArray(body.messages) ? body.messages.slice(0, 6) : [],
      temperature: typeof body.temperature === "number" ? body.temperature : 0.5,
      max_tokens: upstreamModel.includes("4v") ? 1024 : 2048,
    };

    const upstreamResp = await fetch(`${upstreamBase}/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${apiKey}`,
      },
      body: JSON.stringify(forwardPayload),
    });

    const respText = await upstreamResp.text();
    return new Response(respText, {
      status: upstreamResp.status,
      headers: {
        ...CORS_HEADERS,
        "Content-Type": "application/json; charset=utf-8",
      },
    });
  },
};
