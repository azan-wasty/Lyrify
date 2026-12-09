"""Quick CLI to inspect Lyrify's unique users and GitHub release downloads.

Usage:
  python tools/analytics.py
  python tools/analytics.py --key YOUR_ANALYTICS_SECRET
  python tools/analytics.py --url https://lyrify-nine.vercel.app/api/stats
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_STATS_URL = "https://lyrify-nine.vercel.app/api/stats"
GITHUB_RELEASES_URL = "https://api.github.com/repos/azan-wasty/Lyrify/releases?per_page=30"


def _get_json(url: str, headers: dict | None = None, timeout: float = 10.0) -> dict | list:
    req = urllib.request.Request(url, headers={"User-Agent": "Lyrify-Analytics-CLI", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_github_releases() -> tuple[int, list[dict]]:
    data = _get_json(GITHUB_RELEASES_URL, {"Accept": "application/vnd.github+json"})
    total = 0
    rows = []
    for rel in data if isinstance(data, list) else []:
        assets = rel.get("assets") or []
        dl = sum(int(a.get("download_count") or 0) for a in assets)
        total += dl
        rows.append({
            "tag": rel.get("tag_name") or rel.get("name") or "unknown",
            "published": (rel.get("published_at") or "")[:10],
            "downloads": dl,
        })
    return total, rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show Lyrify usage and download stats.")
    parser.add_argument("--url", default=os.environ.get("LYRIFY_STATS_URL", DEFAULT_STATS_URL))
    parser.add_argument("--key", default=os.environ.get("ANALYTICS_SECRET", ""))
    parser.add_argument("--github-only", action="store_true", help="Only query GitHub Releases")
    args = parser.parse_args(argv)

    stats = None
    if not args.github_only:
        headers = {"Authorization": f"Bearer {args.key}"} if args.key else {}
        try:
            stats = _get_json(args.url, headers=headers)
        except urllib.error.HTTPError as exc:
            print(f"[stats endpoint] HTTP {exc.code}: {exc.reason}", file=sys.stderr)
        except urllib.error.URLError as exc:
            print(f"[stats endpoint] unreachable ({exc.reason})", file=sys.stderr)

    print("Lyrify Usage Analytics")
    print("=" * 40)

    if isinstance(stats, dict):
        if stats.get("kv_configured"):
            print(f"Unique users (all-time) : {stats.get('unique_users', 0)}")
            print(f"Active today (UTC)      : {stats.get('active_today', 0)}")
            print(f"Active this month       : {stats.get('active_month', 0)}")
            print(f"Site download clicks    : {stats.get('site_downloads', 0)}")
            platforms = stats.get("platforms") or {}
            print(f"Platforms               : windows={platforms.get('windows', 0)}, macos={platforms.get('macos', 0)}")
            versions = stats.get("versions") or {}
            if versions:
                ver_str = ", ".join(f"{k}:{v}" for k, v in sorted(versions.items()))
                print(f"Versions                : {ver_str}")
        else:
            print("Unique users            : (Redis/KV not connected on Vercel yet)")
        gh_total = stats.get("github_downloads_total")
        gh_releases = stats.get("github_releases") or []
    else:
        gh_total, gh_releases = fetch_github_releases()

    print(f"GitHub downloads (total): {gh_total if gh_total is not None else 'unavailable'}")
    if gh_releases:
        print("\nGitHub Releases:")
        for r in gh_releases:
            tag = r.get("tag", "?")
            pub = (r.get("published_at") or r.get("published") or "")[:10]
            dl = r.get("downloads", 0)
            print(f"  {tag:<12} {pub:<12} {dl} downloads")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
