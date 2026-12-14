import { getRedisConfig, redisPipeline } from "./_redis.js";

const VALID_EVENTS = new Set(["install", "ping", "download"]);
const ID_RE = /^[a-zA-Z0-9-]{8,64}$/;
const VERSION_RE = /^[a-zA-Z0-9._-]{1,32}$/;
const DEV_VERSION_RE = /(-ci|-dev|-test|^0\.0\.0|^unknown$)/i;
const BOT_UA_RE = /(bot|crawl|spider|headless|curl|wget|python-urllib|python-requests|go-http|axios|node-fetch|slurp|bingpreview|facebookexternalhit|github-actions)/i;

function cleanPlatform(raw) {
  const p = String(raw || "").toLowerCase();
  if (p === "windows" || p === "win32") return "windows";
  if (p === "macos" || p === "darwin") return "macos";
  return "other";
}

export default async function handler(req, res) {
  if (req.method === "OPTIONS") {
    res.setHeader("Access-Control-Allow-Origin", "*");
    res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
    res.setHeader("Access-Control-Allow-Headers", "Content-Type");
    return res.status(204).end();
  }

  if (req.method !== "POST") {
    return res.status(405).json({ error: "Method not allowed" });
  }

  let body = req.body;
  if (typeof body === "string") {
    try {
      body = JSON.parse(body);
    } catch {
      return res.status(400).json({ error: "Invalid JSON" });
    }
  }
  if (!body || typeof body !== "object") {
    return res.status(400).json({ error: "Invalid payload" });
  }

  const event = String(body.event || "").trim().toLowerCase();
  if (!VALID_EVENTS.has(event)) {
    return res.status(400).json({ error: "Invalid event" });
  }

  if (!getRedisConfig()) {
    return res.status(200).json({ ok: true, configured: false });
  }

  const now = new Date();
  const dayKey = now.toISOString().slice(0, 10);
  const monthKey = dayKey.slice(0, 7);

  const ua = String(req.headers["user-agent"] || "");
  if (BOT_UA_RE.test(ua)) {
    return res.status(200).json({ ok: true, ignored: "bot" });
  }

  try {
    if (event === "download") {
      await redisPipeline([
        ["INCR", "lyrify:site_downloads"],
        ["INCR", `lyrify:site_downloads:${dayKey}`],
        ["EXPIRE", `lyrify:site_downloads:${dayKey}`, 7776000],
      ]);
      return res.status(200).json({ ok: true, configured: true });
    }

    const installId = String(body.install_id || "").trim();
    if (!ID_RE.test(installId)) {
      return res.status(400).json({ error: "Invalid install_id" });
    }

    const versionRaw = String(body.version || "unknown").trim();
    const version = VERSION_RE.test(versionRaw) ? versionRaw : "unknown";
    if (DEV_VERSION_RE.test(version)) {
      return res.status(200).json({ ok: true, ignored: "dev" });
    }
    const platform = cleanPlatform(body.platform);

    await redisPipeline([
      ["SADD", "lyrify:users", installId],
      ["SADD", `lyrify:dau:${dayKey}`, installId],
      ["EXPIRE", `lyrify:dau:${dayKey}`, 7776000],
      ["SADD", `lyrify:mau:${monthKey}`, installId],
      ["EXPIRE", `lyrify:mau:${monthKey}`, 7776000],
      ["HSET", "lyrify:user_version", installId, version],
      ["SADD", `lyrify:platform:${platform}`, installId],
      ["HINCRBY", "lyrify:events", event, 1],
    ]);

    return res.status(200).json({ ok: true, configured: true });
  } catch (err) {
    console.error("Telemetry ping error:", err);
    return res.status(500).json({ error: "Storage error" });
  }
}
