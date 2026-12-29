"""Draws the GitHub activity cards on the profile README from live GitHub data.

Usage: GITHUB_TOKEN=... python scripts/profile_cards.py <login> <output folder>

Uses only the Python standard library. Text is drawn as outlines (glyphs.json),
because GitHub does not load web fonts inside README images.
"""
import collections
import datetime as dt
import json
import os
import pathlib
import sys
import urllib.request
from xml.sax.saxutils import escape

GLYPHS = json.loads(pathlib.Path(__file__).with_name("glyphs.json").read_text(encoding="utf-8"))
PANEL, WHITE, SUB, BAR, LINE = "#17122F", "#FFFFFF", "#BDB5EA", "#8F83FF", "#4A3F86"

# Same thresholds as github.com/ryo-ma/github-profile-trophy
RANKS = ("SSS", "SS", "S", "AAA", "AA", "A", "B", "C")
LEVELS = {
    "contributions": (4000, 2000, 1000, 500, 200, 100, 10, 1),
    "stars": (2000, 700, 200, 100, 50, 30, 10, 1),
    "followers": (1000, 400, 200, 100, 50, 20, 10, 1),
    "issues": (1000, 500, 200, 100, 50, 20, 10, 1),
    "pulls": (1000, 500, 200, 100, 50, 20, 10, 1),
    "repos": (50, 45, 40, 35, 30, 20, 10, 1),
    "days": (7000, 5500, 4000, 2800, 1800, 1100, 600, 200),
}
# highlight, light, dark, shadow, letter
METALS = {
    "S": ("#FFF0B0", "#FFCE4A", "#D98E04", "#8A5200", "#5A3400"),
    "A": ("#FFFFFF", "#CDD5E3", "#8A97B0", "#4C566C", "#2E3648"),
    "B": ("#FFFFFF", "#CDD5E3", "#8A97B0", "#4C566C", "#2E3648"),
    "C": ("#FFD9BC", "#E59A66", "#A85A2B", "#642F12", "#4A200A"),
    "-": ("#6F668F", "#544B78", "#3A3260", "#241D45", "#BDB5EA"),
}


# ---------- data ----------
def query(token, text, **variables):
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": text, "variables": variables}).encode(),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "profile-cards"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.load(response)
    if body.get("errors") or not (body.get("data") or {}).get("user"):
        raise SystemExit(f"GitHub API error: {body.get('errors') or 'user not found'}")
    return body["data"]["user"]


def last_months(today, count=12):
    index = today.year * 12 + today.month - 1
    return [divmod(i, 12) for i in range(index - count + 1, index + 1)]  # (year, month - 1)


def fetch(token, login, now):
    months = last_months(now)
    start = f"{months[0][0]}-{months[0][1] + 1:02d}-01T00:00:00Z"
    user = query(token, """
      query($login: String!, $start: DateTime!, $end: DateTime!) { user(login: $login) {
        createdAt
        followers { totalCount } issues { totalCount } pullRequests { totalCount }
        allRepos: repositories(ownerAffiliations: OWNER, privacy: PUBLIC) { totalCount }
        repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false,
                     orderBy: {field: PUSHED_AT, direction: DESC}) {
          nodes { stargazerCount languages(first: 50) { edges { size node { name } } } } }
        contributionsCollection(from: $start, to: $end) {
          contributionCalendar { weeks { contributionDays { date contributionCount } } } }
      } }""", login=login, start=start, end=now.strftime("%Y-%m-%dT%H:%M:%SZ"))

    created = dt.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))
    years = query(token, "query($login: String!) { user(login: $login) {" + "".join(
        f' y{y}: contributionsCollection(from: "{y}-01-01T00:00:00Z", to: "{y}-12-31T23:59:59Z")'
        " { contributionCalendar { totalContributions } }" for y in range(created.year, now.year + 1)) + " } }", login=login)

    per_month, active = collections.Counter(), 0
    for week in user["contributionsCollection"]["contributionCalendar"]["weeks"]:
        for day in week["contributionDays"]:
            key = (int(day["date"][:4]), int(day["date"][5:7]) - 1)
            if key in months:
                per_month[key] += day["contributionCount"]
                active += day["contributionCount"] > 0
    languages = collections.Counter()
    for repo in user["repositories"]["nodes"]:
        for edge in repo["languages"]["edges"]:
            languages[edge["node"]["name"]] += edge["size"]
    return {
        "months": [(month, per_month[(year, month)]) for year, month in months],
        "active": active,
        "languages": languages,
        "all_time": sum(y["contributionCalendar"]["totalContributions"] for y in years.values()),
        "stars": sum(r["stargazerCount"] for r in user["repositories"]["nodes"]),
        "followers": user["followers"]["totalCount"],
        "issues": user["issues"]["totalCount"],
        "pulls": user["pullRequests"]["totalCount"],
        "repos": user["allRepos"]["totalCount"],
        "since": created.year,
        "days": (now - created).days,
    }


# ---------- drawing ----------
def text_width(value, size, weight=600, spacing=0.0):
    font = GLYPHS[str(weight)]
    return sum(font.get(c, font["?"])[0] * size / GLYPHS["unitsPerEm"] + spacing * size for c in value)


def text(value, x, y, size, color=WHITE, weight=600, spacing=0.0, anchor="start", max_width=None):
    """One line of outlined text with its baseline at y. Shrinks to fit max_width."""
    value = str(value)
    if max_width and text_width(value, size, weight, spacing) > max_width:
        size *= max_width / text_width(value, size, weight, spacing)
    x -= {"start": 0, "middle": 0.5, "end": 1}[anchor] * text_width(value, size, weight, spacing)
    font, scale, pen, parts = GLYPHS[str(weight)], size / GLYPHS["unitsPerEm"], 0, []
    for char in value:
        advance, path = font.get(char, font["?"])
        if path:
            parts.append(f'<path transform="translate({pen:.0f})" d="{path}"/>')
        pen += advance + spacing * GLYPHS["unitsPerEm"]
    return f'<g fill="{color}" transform="translate({x:.1f} {y:.1f}) scale({scale:.5f} {-scale:.5f})">{"".join(parts)}</g>'


def card(width, height, label, body, radius=28):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{escape(label, {chr(34): "&quot;"})}"><title>{escape(label)}</title>'
            f'<rect width="{width}" height="{height}" rx="{radius}" fill="{PANEL}"/>{body}</svg>\n')


def contributions_card(data):
    counts = [n for _, n in data["months"]]
    total, top = sum(counts), max(counts)
    body = text(f"{total:,}", 52, 136, 112, spacing=-0.04)
    body += text("contributions in 12 months", 56, 198, 42, spacing=-0.005)
    body += text(f"Active on {data['active']} days", 56, 246, 34, SUB, 500)
    peak = counts.index(top)
    for i, (month, count) in enumerate(data["months"]):
        x, height = 56 + i * 63.2, max(4, 218 * count / top) if top else 4
        round_top = min(8, height / 2)
        body += (f'<path fill="{BAR}" d="M{x:.1f} 548v{-(height - round_top):.1f}q0 {-round_top:.1f} 8 {-round_top:.1f}h28'
                 f'q8 0 8 {round_top:.1f}v{height - round_top:.1f}z"/>')
        body += text("JFMAMJJASOND"[month], x + 22, 594, 32, SUB, 500, anchor="middle")
        if top and i == peak:
            body += text(f"{count:,}", min(x + 22, 770), 548 - height - 14, 36, anchor="middle")
    body += f'<rect x="56" y="548" width="748" height="3" fill="{LINE}"/>'
    return card(860, 640, f"{total:,} contributions in the last 12 months, active on {data['active']} days", body)


def languages_card(data):
    total = sum(data["languages"].values()) or 1
    rows = [(name, round(100 * size / total, 1)) for name, size in data["languages"].most_common(5)]
    if len(data["languages"]) > 5:
        rows.append(("Other", max(0.0, round(100 - sum(p for _, p in rows), 1))))
    body = text("Top languages", 54, 98, 56, spacing=-0.02)
    biggest = max((p for _, p in rows), default=1) or 1
    for i, (name, percent) in enumerate(rows):
        y = 140 + i * 78
        width = max(4, 420 * percent / biggest)
        r = min(8, width / 2)
        body += text(name, 56, y + 43, 42, max_width=170)
        body += (f'<path fill="{BAR}" d="M236 {y + 13}h{width - r:.1f}q{r:.1f} 0 {r:.1f} 8v16q0 8 {-r:.1f} 8h{-(width - r):.1f}z"/>')
        body += text(f"{percent:.1f}%", 804, y + 42, 40, SUB, 500, anchor="end")
    body += f'<rect x="234" y="144" width="3" height="446" fill="{LINE}"/>'
    return card(860, 640, "Top languages: " + ", ".join(f"{n} {p:.1f}%" for n, p in rows), body)


def rank_for(kind, value):
    return next((r for r, need in zip(RANKS, LEVELS[kind]) if value >= need), "-")


def cup(rank):
    m = rank[0]
    ink, shadow = METALS[m][4], METALS[m][3]
    size = {1: 92, 2: 66, 3: 48}[len(rank)]
    return (
        f'<path d="M62 44H28c-4 48 14 78 54 84M178 44h34c4 48-14 78-54 84" fill="none" stroke="url(#h{m})" stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="M54 22h132c0 72-14 118-50 134v22h-32v-22C68 140 54 94 54 22z" fill="url(#m{m})"/>'
        f'<rect x="46" y="12" width="148" height="18" rx="9" fill="url(#m{m})"/><rect x="46" y="26" width="148" height="4" rx="2" fill="{shadow}" opacity=".28"/>'
        f'<path d="M104 160h32v6h-32z" fill="{shadow}" opacity=".35"/><path d="M92 178h56l10 22H82z" fill="url(#m{m})"/>'
        f'<rect x="62" y="200" width="116" height="44" rx="7" fill="{LINE}"/><rect x="62" y="200" width="116" height="6" rx="3" fill="#6A5DB8"/>'
        f'<rect x="84" y="215" width="72" height="16" rx="4" fill="url(#m{m})"/>'
        + text(rank, 120, 84 + size * 0.35, size, ink, anchor="middle"))


def trophies_card(data):
    n_languages = len(data["languages"])
    trophies = [
        (rank_for("contributions", data["all_time"]), "Contributions", f"{data['all_time']:,}"),
        ("S" if n_languages >= 10 else "B" if n_languages else "-", "Languages", f"{n_languages} used"),
        (rank_for("repos", data["repos"]), "Repositories", f"{data['repos']} public"),
        (rank_for("issues", data["issues"]), "Issues", f"{data['issues']:,} opened"),
        (rank_for("days", data["days"]), "Experience", f"Since {data['since']}"),
        (rank_for("stars", data["stars"]), "Stars", f"{data['stars']:,} earned"),
        (rank_for("followers", data["followers"]), "Followers", f"{data['followers']:,} so far"),
        (rank_for("pulls", data["pulls"]), "Pull requests", f"{data['pulls']:,} opened"),
    ]
    trophies.sort(key=lambda t: (*RANKS, "-").index(t[0]))  # best first, order kept within a rank
    body = "<defs>"
    for m in dict.fromkeys(t[0][0] for t in trophies):
        a, b, c = METALS[m][:3]
        body += (f'<linearGradient id="m{m}" x1="0" x2="1"><stop offset="0" stop-color="{c}"/><stop offset=".22" stop-color="{b}"/>'
                 f'<stop offset=".4" stop-color="{a}"/><stop offset=".62" stop-color="{b}"/><stop offset="1" stop-color="{c}"/></linearGradient>'
                 f'<linearGradient id="h{m}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{b}"/><stop offset="1" stop-color="{c}"/></linearGradient>')
    body += "</defs>" + text("Trophies", 56, 94, 56, spacing=-0.02)
    for i, (rank, name, detail) in enumerate(trophies):
        x, y = 56 + (i % 4) * 419, 140 + (i // 4) * 132
        body += f'<g transform="translate({x} {y}) scale(.4)">{cup(rank)}</g>'
        body += text(name, x + 112, y + 43, 42, spacing=-0.015) + text(detail, x + 112, y + 88, 36, SUB, 500)
    return card(1760, 420, "Trophies: " + "; ".join(f"{n} {r} rank, {d}" for r, n, d in trophies), body)


def main():
    login, out = sys.argv[1], pathlib.Path(sys.argv[2])
    data = fetch(os.environ["GITHUB_TOKEN"], login, dt.datetime.now(dt.timezone.utc))
    # Draw everything before writing, so a failure never leaves half a set.
    cards = {"contributions.svg": contributions_card(data), "languages.svg": languages_card(data), "trophies.svg": trophies_card(data)}
    out.mkdir(parents=True, exist_ok=True)
    for name, svg in cards.items():
        (out / name).write_text(svg, encoding="utf-8", newline="\n")
    print({k: v for k, v in data.items() if k != "languages"}, data["languages"].most_common(6))


if __name__ == "__main__":
    main()
