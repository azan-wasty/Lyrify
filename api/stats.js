import crypto from "node:crypto";
import { getRedisConfig, hgetallToObject, redisPipeline } from "./_redis.js";

const GITHUB_RELEASES_URL = "https://api.github.com/repos/azan-wasty/Lyrify/releases?per_page=100";

const INSTALLER_RE = /\.(exe|msi|dmg|pkg|appimage|deb|rpm|zip)$/i;
const EXCLUDE_ASSET_RE = /(\.blockmap|\.sha256|\.sha512|\.sig|\.asc|\.yml|\.yaml|\.txt|\.json|\.pdb|^latest|^source|symbols|debug)/i;

function isInstallerAsset(asset) {
  const name = String(asset?.name || "").trim();
  if (!name) return false;
  if (EXCLUDE_ASSET_RE.test(name)) return false;
  return INSTALLER_RE.test(name);
}

async function fetchGitHubDownloads() {
  try {
    const headers = {
      Accept: "application/vnd.github+json",
      "User-Agent": "Lyrify-Analytics",
    };
    if (process.env.GITHUB_TOKEN) {
      headers.Authorization = `Bearer ${process.env.GITHUB_TOKEN}`;
    }
    const res = await fetch(GITHUB_RELEASES_URL, { headers });
    if (!res.ok) return { total: null, releases: [], error: `GitHub HTTP ${res.status}` };
    const releases = await res.json();
    if (!Array.isArray(releases)) return { total: null, releases: [] };

    let total = 0;
    const summary = releases
      .filter((rel) => !rel.draft)
      .map((rel) => {
        const assets = Array.isArray(rel.assets) ? rel.assets : [];
        const installerAssets = assets.filter(isInstallerAsset);
        const downloads = installerAssets.reduce((acc, a) => acc + (Number(a.download_count) || 0), 0);
        total += downloads;
        return {
          tag: rel.tag_name || rel.name || "unknown",
          prerelease: Boolean(rel.prerelease),
          published_at: rel.published_at || null,
          downloads,
        };
      });

    return { total, releases: summary };
  } catch (err) {
    return { total: null, releases: [], error: err.message };
  }
}

export default async function handler(req, res) {
  if (req.method !== "GET") {
    return res.status(405).json({ error: "Method not allowed" });
  }

  const secret = (process.env.ANALYTICS_SECRET || "").trim();
  if (!secret) {
    return res.status(503).json({ error: "Analytics endpoint is disabled: ANALYTICS_SECRET is not set" });
  }
  const authHeader = req.headers.authorization || "";
  const bearer = authHeader.startsWith("Bearer ") ? authHeader.slice(7).trim() : "";
  const secretBuf = Buffer.from(secret, "utf8");
  const bearerBuf = Buffer.from(bearer, "utf8");
  if (bearerBuf.length !== secretBuf.length || !crypto.timingSafeEqual(bearerBuf, secretBuf)) {
    return res.status(401).json({ error: "Unauthorized" });
  }

  const now = new Date();
  const dayKey = now.toISOString().slice(0, 10);
  const monthKey = dayKey.slice(0, 7);

  const githubPromise = fetchGitHubDownloads();
  const kvConfigured = Boolean(getRedisConfig());

  let usage = {
    unique_users: 0,
    active_today: 0,
    active_month: 0,
    site_downloads: 0,
    platforms: { windows: 0, macos: 0, other: 0 },
    versions: {},
    events: {},
  };

  if (kvConfigured) {
    try {
      const results = await redisPipeline([
        ["SCARD", "lyrify:users"],
        ["SCARD", `lyrify:dau:${dayKey}`],
        ["SCARD", `lyrify:mau:${monthKey}`],
        ["SCARD", "lyrify:platform:windows"],
        ["SCARD", "lyrify:platform:macos"],
        ["SCARD", "lyrify:platform:other"],
        ["GET", "lyrify:site_downloads"],
        ["HGETALL", "lyrify:user_version"],
        ["HGETALL", "lyrify:events"],
      ]);

      if (results) {
        const userVersions = hgetallToObject(results[7]);
        const versionCounts = {};
        for (const ver of Object.values(userVersions)) {
          const v = String(ver || "unknown");
          versionCounts[v] = (versionCounts[v] || 0) + 1;
        }

        const rawEvents = hgetallToObject(results[8]);
        const events = {};
        for (const [k, v] of Object.entries(rawEvents)) {
          events[k] = Number(v) || 0;
        }

        usage = {
          unique_users: Number(results[0]) || 0,
          active_today: Number(results[1]) || 0,
          active_month: Number(results[2]) || 0,
          platforms: {
            windows: Number(results[3]) || 0,
            macos: Number(results[4]) || 0,
            other: Number(results[5]) || 0,
          },
          site_downloads: Number(results[6]) || 0,
          versions: versionCounts,
          events,
        };
      }
    } catch (err) {
      console.error("Redis stats error:", err);
      return res.status(500).json({ error: "Storage error" });
    }
  }

  const github = await githubPromise;

  res.setHeader("Cache-Control", "no-store");
  return res.status(200).json({
    kv_configured: kvConfigured,
    secret_protected: Boolean(secret),
    generated_at: now.toISOString(),
    unique_users: usage.unique_users,
    active_today: usage.active_today,
    active_month: usage.active_month,
    site_downloads: usage.site_downloads,
    platforms: usage.platforms,
    versions: usage.versions,
    events: usage.events,
    github_downloads_total: github.total,
    github_releases: github.releases,
    github_error: github.error || null,
  });
}
