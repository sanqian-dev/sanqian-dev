#!/usr/bin/env python3
"""Generate self-hosted dark/light GitHub stats SVG cards for sanqian-dev."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
DATA_PATH = ASSETS / "stats-data.json"
USERNAME = os.environ.get("GITHUB_USERNAME", "sanqian-dev")

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    followers { totalCount }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar { totalContributions }
    }
    origRepos: repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        forkCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    pubRepos: repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        forkCount
      }
    }
  }
}
"""

THEMES = {
    "dark": {
        "card_bg_1": "#090D16",
        "card_bg_2": "#0E1626",
        "sub_bg": "#111C2F",
        "sub_border": "#1E293B",
        "border": "#1E293B",
        "title": "#94A3B8",
        "muted": "#64748B",
        "text": "#F8FAFC",
        "text_sec": "#CBD5E1",
        "star": "#FBBF24",
        "fork": "#38BDF8",
        "accent": "#38BDF8",
        "bar_bg": "#1E293B",
        "ps_color": "#58A6FF",
    },
    "light": {
        "card_bg_1": "#FFFFFF",
        "card_bg_2": "#F8FAFC",
        "sub_bg": "#F8FAFC",
        "sub_border": "#E2E8F0",
        "border": "#E2E8F0",
        "title": "#64748B",
        "muted": "#94A3B8",
        "text": "#0F172A",
        "text_sec": "#334155",
        "star": "#D97706",
        "fork": "#0284C7",
        "accent": "#0284C7",
        "bar_bg": "#E2E8F0",
        "ps_color": "#2563EB",
    },
}


def load_cached() -> dict:
    if DATA_PATH.exists():
        return json.loads(DATA_PATH.read_text(encoding="utf-8"))
    return {}


def fetch_live(token: str, cached: dict) -> dict | None:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": USERNAME}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{USERNAME}-profile-stats",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"WARN: GraphQL fetch failed ({exc}); using cached stats.")
        return None

    user = (body.get("data") or {}).get("user")
    if not user:
        print("WARN: GraphQL returned no user data; using cached stats.")
        return None

    cc = user.get("contributionsCollection") or {}
    orig_nodes = (user.get("origRepos") or {}).get("nodes") or []
    pub_nodes = (user.get("pubRepos") or {}).get("nodes") or []

    lang_sizes: dict[str, int] = defaultdict(int)
    lang_colors: dict[str, str] = {}
    for repo in orig_nodes:
        for edge in ((repo.get("languages") or {}).get("edges") or []):
            node = edge.get("node") or {}
            name = node.get("name")
            if name:
                lang_sizes[name] += int(edge.get("size") or 0)
                if node.get("color"):
                    lang_colors[name] = node["color"]

    total_bytes = sum(lang_sizes.values()) or 1
    top_langs = [
        {
            "name": name,
            "bytes": size,
            "pct": round(size * 100.0 / total_bytes, 1),
            "color": lang_colors.get(name, "#64748B"),
        }
        for name, size in sorted(lang_sizes.items(), key=lambda item: item[1], reverse=True)[:6]
    ]

    cal_total = int((cc.get("contributionCalendar") or {}).get("totalContributions") or 0)
    commits_1y = int(cc.get("totalCommitContributions") or 0)
    prs_1y = int(cc.get("totalPullRequestContributions") or 0)
    issues_1y = int(cc.get("totalIssueContributions") or 0)

    # Preserve last non-zero contribution counts if a scoped token cannot read contributions.
    if cal_total == 0 and cached.get("contributions_1y"):
        cal_total = int(cached["contributions_1y"])
        commits_1y = int(cached.get("commits_1y", commits_1y))
        prs_1y = int(cached.get("prs_1y", prs_1y))
        issues_1y = int(cached.get("issues_1y", issues_1y))

    new_data = {
        "login": user.get("login", USERNAME),
        "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "followers": int((user.get("followers") or {}).get("totalCount") or 0),
        "public_repos": int((user.get("pubRepos") or {}).get("totalCount") or len(pub_nodes)),
        "original_public_repos": int((user.get("origRepos") or {}).get("totalCount") or len(orig_nodes)),
        "total_stars": sum(int(r.get("stargazerCount") or 0) for r in pub_nodes),
        "total_forks": sum(int(r.get("forkCount") or 0) for r in pub_nodes),
        "contributions_1y": cal_total,
        "commits_1y": commits_1y,
        "prs_1y": prs_1y,
        "issues_1y": issues_1y,
        "top_langs": top_langs or cached.get("top_langs", []),
    }
    compare_keys = (
        "followers",
        "public_repos",
        "original_public_repos",
        "total_stars",
        "total_forks",
        "contributions_1y",
        "commits_1y",
        "prs_1y",
        "issues_1y",
        "top_langs",
    )
    if cached and all(new_data.get(k) == cached.get(k) for k in compare_keys):
        new_data["updated_at"] = cached.get("updated_at", new_data["updated_at"])
    return new_data


def fmt_int(n: int) -> str:
    return f"{n:,}"


def render_svg(data: dict, mode: str) -> str:
    t = THEMES[mode]
    langs = data.get("top_langs") or []

    # Build segmented language bar (width = 532)
    bar_w = 532.0
    gap = 2.0
    total_pct = sum(float(l["pct"]) for l in langs) or 100.0
    usable_w = bar_w - gap * max(len(langs) - 1, 0)
    bar_segments = []
    cursor = 0.0
    for idx, lang in enumerate(langs):
        seg_w = max(4.0, usable_w * (float(lang["pct"]) / total_pct))
        if idx == len(langs) - 1:
            seg_w = max(4.0, bar_w - cursor)
        color = t["ps_color"] if lang["name"] == "PowerShell" else lang.get("color", "#64748B")
        bar_segments.append(
            f'<rect x="{cursor:.1f}" y="0" width="{seg_w:.1f}" height="12" rx="3" fill="{html.escape(color)}"/>'
        )
        cursor += seg_w + gap

    # Build 2x3 language legend grid
    legend_items = []
    for idx, lang in enumerate(langs[:6]):
        col = idx % 2
        row = idx // 2
        x = col * 276
        y = row * 31
        color = t["ps_color"] if lang["name"] == "PowerShell" else lang.get("color", "#64748B")
        name = html.escape(lang["name"])
        pct = f'{float(lang["pct"]):.1f}%'
        legend_items.append(
            f'<g transform="translate({x}, {y})">'
            f'<circle cx="6" cy="10" r="5" fill="{html.escape(color)}"/>'
            f'<text x="20" y="14.5" fill="{t["text_sec"]}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Arial, sans-serif" font-size="13.5" font-weight="500">{name}</text>'
            f'<text x="252" y="14.5" text-anchor="end" fill="{t["muted"]}" font-family="\'SFMono-Regular\', Consolas, \'Liberation Mono\', Menlo, monospace" font-size="12.5">{pct}</text>'
            f"</g>"
        )

    updated = html.escape(str(data.get("updated_at", "")))
    stars = fmt_int(int(data.get("total_stars", 0)))
    forks = fmt_int(int(data.get("total_forks", 0)))
    contribs = fmt_int(int(data.get("contributions_1y", 0)))
    prs = fmt_int(int(data.get("prs_1y", 0)))
    pub_repos = fmt_int(int(data.get("public_repos", 0)))
    orig_repos = fmt_int(int(data.get("original_public_repos", 0)))

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="236" viewBox="0 0 1200 236" fill="none" role="img" aria-label="GitHub Stats for {html.escape(USERNAME)}">
  <defs>
    <linearGradient id="card-bg-{mode}" x1="0" y1="0" x2="588" y2="236" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["card_bg_1"]}"/>
      <stop offset="100%" stop-color="{t["card_bg_2"]}"/>
    </linearGradient>
    <clipPath id="bar-clip-{mode}">
      <rect width="532" height="12" rx="6"/>
    </clipPath>
  </defs>

  <!-- Left Card: GitHub Metrics -->
  <g>
    <rect x="0.5" y="0.5" width="587" height="235" rx="14" fill="url(#card-bg-{mode})" stroke="{t["border"]}" stroke-width="1"/>
    <text x="28" y="36" fill="{t["title"]}" font-family="'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace" font-size="12" font-weight="600" letter-spacing="1.2">GITHUB METRICS</text>
    <text x="560" y="36" text-anchor="end" fill="{t["muted"]}" font-family="'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace" font-size="11">UPDATED {updated}</text>

    <!-- Top Row: Stars & Forks -->
    <g transform="translate(28, 54)">
      <!-- Total Stars -->
      <rect x="0" y="0" width="258" height="82" rx="10" fill="{t["sub_bg"]}" stroke="{t["sub_border"]}" stroke-width="1"/>
      <path d="M26 21.5L28.5 26.6L34.1 27.4L30 31.3L31 36.9L26 34.2L21 36.9L22 31.3L17.9 27.4L23.5 26.6L26 21.5Z" fill="{t["star"]}"/>
      <text x="44" y="33" fill="{t["title"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="13" font-weight="500">Total Stars</text>
      <text x="20" y="68" fill="{t["text"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="30" font-weight="700" letter-spacing="-0.5">{stars}</text>

      <!-- Total Forks -->
      <rect x="274" y="0" width="258" height="82" rx="10" fill="{t["sub_bg"]}" stroke="{t["sub_border"]}" stroke-width="1"/>
      <g transform="translate(292, 20)" stroke="{t["fork"]}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none">
        <circle cx="4" cy="4" r="2.3"/>
        <circle cx="14" cy="4" r="2.3"/>
        <circle cx="9" cy="15" r="2.3"/>
        <path d="M4 6.5V8.5C4 9.9 5.1 11 6.5 11H11.5C12.9 11 14 9.9 14 8.5V6.5"/>
        <line x1="9" y1="11" x2="9" y2="12.7"/>
      </g>
      <text x="318" y="33" fill="{t["title"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="13" font-weight="500">Total Forks</text>
      <text x="294" y="68" fill="{t["text"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="30" font-weight="700" letter-spacing="-0.5">{forks}</text>
    </g>

    <!-- Bottom Row: Contributions / PRs / Public Repos -->
    <g transform="translate(28, 150)">
      <rect x="0" y="0" width="168" height="62" rx="10" fill="{t["sub_bg"]}" stroke="{t["sub_border"]}" stroke-width="1"/>
      <text x="16" y="24" fill="{t["muted"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="12" font-weight="500">Contributions (1Y)</text>
      <text x="16" y="50" fill="{t["text"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="22" font-weight="700">{contribs}</text>

      <rect x="182" y="0" width="168" height="62" rx="10" fill="{t["sub_bg"]}" stroke="{t["sub_border"]}" stroke-width="1"/>
      <text x="198" y="24" fill="{t["muted"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="12" font-weight="500">Pull Requests (1Y)</text>
      <text x="198" y="50" fill="{t["text"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="22" font-weight="700">{prs}</text>

      <rect x="364" y="0" width="168" height="62" rx="10" fill="{t["sub_bg"]}" stroke="{t["sub_border"]}" stroke-width="1"/>
      <text x="380" y="24" fill="{t["muted"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="12" font-weight="500">Public Repos</text>
      <text x="380" y="50" fill="{t["text"]}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif" font-size="22" font-weight="700">{pub_repos}</text>
    </g>
  </g>

  <!-- Right Card: Language Distribution -->
  <g transform="translate(612, 0)">
    <rect x="0.5" y="0.5" width="587" height="235" rx="14" fill="url(#card-bg-{mode})" stroke="{t["border"]}" stroke-width="1"/>
    <text x="28" y="36" fill="{t["title"]}" font-family="'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace" font-size="12" font-weight="600" letter-spacing="1.2">LANGUAGE DISTRIBUTION</text>
    <text x="560" y="36" text-anchor="end" fill="{t["muted"]}" font-family="'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace" font-size="11">{orig_repos} ORIGINAL REPOS</text>

    <!-- Segmented Progress Bar -->
    <g transform="translate(28, 60)">
      <rect width="532" height="12" rx="6" fill="{t["bar_bg"]}"/>
      <g clip-path="url(#bar-clip-{mode})">
        {"".join(bar_segments)}
      </g>
    </g>

    <!-- 2x3 Language Legend -->
    <g transform="translate(28, 94)">
      {"".join(legend_items)}
    </g>

    <!-- Footer note -->
    <text x="28" y="210" fill="{t["muted"]}" font-family="'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace" font-size="11">Auto-synced via GitHub Actions · Byte share across non-fork public repos</text>
  </g>
</svg>
'''


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    cached = load_cached()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    data = fetch_live(token, cached) if token else None
    if data is None:
        if not cached:
            raise SystemExit("No GITHUB_TOKEN and no cached assets/stats-data.json found.")
        data = cached
    else:
        DATA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    (ASSETS / "stats-dark.svg").write_text(render_svg(data, "dark"), encoding="utf-8")
    (ASSETS / "stats-light.svg").write_text(render_svg(data, "light"), encoding="utf-8")
    print(
        f"Generated stats SVGs for {data.get('login')}: "
        f"stars={data.get('total_stars')}, forks={data.get('total_forks')}, "
        f"contribs={data.get('contributions_1y')}"
    )


if __name__ == "__main__":
    main()
