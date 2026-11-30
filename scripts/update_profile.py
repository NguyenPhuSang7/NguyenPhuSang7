#!/usr/bin/env python3
"""Regenerate README.md and the pixel SVGs from live GitHub data.

Env: GH_TOKEN (required), GH_USER (required).
Reads templates/*.template.*, writes README.md, assets/pixel-studio.svg,
assets/activity.svg. Standard library only.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"

LANG_COLORS = {
    "HTML": "#e8742c", "CSS": "#9b6bdc", "JavaScript": "#f2c94c",
    "TypeScript": "#3b82f6", "Python": "#4c8bd6", "Java": "#e04b4b",
    "C": "#8a8fa8", "C++": "#e0609b", "C#": "#4cc15c", "Go": "#38c7d8",
    "Rust": "#c9802e", "PHP": "#8f7be0", "Shell": "#6df08a",
}
DEFAULT_BOOKS = ["#e04b4b", "#f2c94c", "#9b6bdc", "#4cc15c", "#e8742c"]
LEVELS = {
    "NONE": "#161b22", "FIRST_QUARTILE": "#0e4429", "SECOND_QUARTILE": "#006d32",
    "THIRD_QUARTILE": "#26a641", "FOURTH_QUARTILE": "#39d353",
}

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    name login avatarUrl
    followers { totalCount }
    repositories(ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false,
                 first: 100, orderBy: {field: PUSHED_AT, direction: DESC}) {
      totalCount
      nodes { name nameWithOwner description stargazerCount url
              primaryLanguage { name } }
    }
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount contributionLevel } }
      }
    }
  }
}
"""

REPO_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    name nameWithOwner description stargazerCount url
    primaryLanguage { name }
  }
}
"""


def featured_repos():
    """Repos listed in config.json ("featured": ["owner/name"]), shown first."""
    cfg = ROOT / "config.json"
    if not cfg.exists():
        return []
    found = []
    for full in json.loads(cfg.read_text(encoding="utf-8")).get("featured", []):
        owner, _, name = full.partition("/")
        res = request(API + "/graphql", {"query": REPO_QUERY,
                                         "variables": {"owner": owner, "name": name}})
        node = (res.get("data") or {}).get("repository")
        if node:
            found.append(node)
        else:
            print("warning: featured repo not found: %s" % full, file=sys.stderr)
    return found


def request(url, payload=None):
    headers = {
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json",
        "User-Agent": "profile-readme-updater",
    }
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch(login):
    now = datetime.utcnow()
    res = request(API + "/graphql", {"query": QUERY, "variables": {
        "login": login,
        "from": (now - timedelta(days=364)).strftime("%Y-%m-%dT00:00:00Z"),
        "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }})
    if "errors" in res or not res.get("data", {}).get("user"):
        sys.exit("GraphQL error: %s" % res.get("errors", res))
    user = res["data"]["user"]

    commits = []
    try:
        events = request("%s/users/%s/events/public?per_page=50" % (API, login))
        for ev in events:
            if ev["type"] != "PushEvent":
                continue
            repo = ev["repo"]["name"].split("/")[-1]
            for c in reversed(ev["payload"].get("commits", [])):
                commits.append("%s: %s" % (repo, c["message"].splitlines()[0]))
    except Exception as exc:  # events are optional
        print("warning: could not read events: %s" % exc, file=sys.stderr)
    user["recent_commits"] = commits[:7]
    user["featured"] = featured_repos()
    return user


def streaks(days):
    counts = [d["contributionCount"] for d in days]
    best = run = 0
    for c in counts:
        run = run + 1 if c > 0 else 0
        best = max(best, run)
    current = 0
    i = len(counts) - 1
    if i >= 0 and counts[i] == 0:  # today may not have commits yet
        i -= 1
    while i >= 0 and counts[i] > 0:
        current += 1
        i -= 1
    return current, best


def activity_svg(weeks):
    cell, gap, pad = 10, 3, 14
    width = pad * 2 + len(weeks) * (cell + gap) - gap
    height = pad * 2 + 7 * (cell + gap) - gap
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
           'width="%d" height="%d" shape-rendering="crispEdges">' %
           (width, height, width, height),
           '<rect width="%d" height="%d" rx="6" fill="#0d1117"/>' % (width, height)]
    for x, week in enumerate(weeks):
        for day in week["contributionDays"]:
            y = datetime.strptime(day["date"], "%Y-%m-%d").weekday()
            y = (y + 1) % 7  # Sunday first, as on GitHub
            out.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>' % (
                pad + x * (cell + gap), pad + y * (cell + gap), cell, cell,
                LEVELS.get(day["contributionLevel"], LEVELS["NONE"])))
    out.append("</svg>")
    return "\n".join(out)


def monitor_text(lines):
    if not lines:
        lines = ["no recent public commits"]
    block = ["$ git log --oneline"] + lines
    block = [b if len(b) <= 36 else b[:35] + "…" for b in block]
    step = 12
    texts, y = [], 82
    for _ in range(2):  # twice, so the scroll loops seamlessly
        for line in block:
            texts.append('<text x="239" y="%d">%s</text>' % (y, escape(line)))
            y += step
    return "\n      ".join(texts), step * len(block)


def books(repos):
    colors = []
    for repo in repos:
        lang = (repo.get("primaryLanguage") or {}).get("name")
        color = LANG_COLORS.get(lang)
        if color and color not in colors:
            colors.append(color)
    for color in DEFAULT_BOOKS:
        if len(colors) >= 5:
            break
        if color not in colors:
            colors.append(color)
    out, x = [], 462
    heights = [28, 22, 32, 24, 26]
    for i, color in enumerate(colors[:5]):
        h = heights[i]
        out.append('<rect x="%d" y="%d" width="12" height="%d" fill="%s"/>' % (
            x, 98 - h, h, color))
        x += 14
    return "\n  ".join(out)


def project_cell(repo, login):
    lang = (repo.get("primaryLanguage") or {}).get("name") or "—"
    desc = escape(repo.get("description") or "No description yet.")
    owned = repo["nameWithOwner"].lower().startswith(login.lower() + "/")
    label = repo["name"] if owned else repo["nameWithOwner"]
    return (
        '<td width="50%%">\n\n**[%s](%s)**<br/>\n<sub>%s</sub><br/>\n'
        '★ %d &nbsp;·&nbsp; `%s`\n\n</td>' % (
            label, repo["url"], desc, repo["stargazerCount"], lang))


def render(user):
    login = user["login"]
    name = user["name"] or login
    repos = [r for r in user["repositories"]["nodes"] if r["name"] != login]
    cal = user["contributionsCollection"]["contributionCalendar"]
    days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    current, best = streaks(days)
    stars = sum(r["stargazerCount"] for r in user["repositories"]["nodes"])
    total = cal["totalContributions"]

    working_on = repos[0]["name"] if repos else "something new"

    featured = user.get("featured", [])
    taken = {r["nameWithOwner"].lower() for r in featured}
    shown = featured + [r for r in repos if r["nameWithOwner"].lower() not in taken]
    cells = [project_cell(r, login) for r in shown[:4]]
    rows = []
    for i in range(0, len(cells), 2):
        pair = cells[i:i + 2]
        if len(pair) == 1:
            pair.append('<td width="50%"></td>')
        rows.append("<tr>\n%s\n</tr>" % "\n".join(pair))
    projects = ('<table width="100%%">\n%s\n</table>' % "\n".join(rows)
                if rows else "_No public projects yet._")

    def k(n):
        return "%.1fK" % (n / 1000) if n >= 1000 else str(n)

    values = {
        "LOGIN": login, "NAME": name,
        "WORKING_ON": working_on, "FOLLOWERS": user["followers"]["totalCount"],
        "REPOS": user["repositories"]["totalCount"], "STARS": stars,
        "TOTAL_K": k(total), "TOTAL": "{:,}".format(total),
        "CURRENT": current, "BEST": best, "PROJECTS": projects,
    }
    readme = (ROOT / "templates" / "README.template.md").read_text(encoding="utf-8")
    for key, val in values.items():
        readme = readme.replace("{{%s}}" % key, str(val))
    (ROOT / "README.md").write_text(readme, encoding="utf-8")

    text, dy = monitor_text(user["recent_commits"])
    svg = (ROOT / "templates" / "pixel-studio.template.svg").read_text(encoding="utf-8")
    for key, val in {
        "NAME_UPPER": escape(name.upper()), "COMMIT_LINES": text,
        "SCROLL_DY": str(dy), "BOOKS": books(shown),
    }.items():
        svg = svg.replace("{{%s}}" % key, val)
    (ROOT / "assets").mkdir(exist_ok=True)
    (ROOT / "assets" / "pixel-studio.svg").write_text(svg, encoding="utf-8")
    (ROOT / "assets" / "activity.svg").write_text(
        activity_svg(cal["weeks"]), encoding="utf-8")


def main():
    login = os.environ.get("GH_USER")
    if not login or not os.environ.get("GH_TOKEN"):
        sys.exit("Set GH_USER and GH_TOKEN")
    render(fetch(login))
    print("Updated README.md and assets for", login)


if __name__ == "__main__":
    main()
