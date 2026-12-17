#!/usr/bin/env python3
"""Merge several GitHub accounts' contribution calendars into one heatmap.

Writes assets/contributions-light.svg and assets/contributions-dark.svg.

Env:
  USERS        comma-separated logins, e.g. "yirufang2001,yirufang-wyze"
  GH_TOKEN     token used for every login (any token can read public calendars)
  TOKEN_<LOGIN> optional per-login override, login upper-cased, "-" -> "_"
               (e.g. TOKEN_YIRUFANG_WYZE)

Private-repo work only shows up if that account has "Private contributions"
turned on (profile page -> Contribution settings), or if its own token is used.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}"""

THEMES = {
    "light": {
        "levels": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
        "text": "#57606a",
        "strong": "#1f2328",
    },
    "dark": {
        "levels": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
        "text": "#8b949e",
        "strong": "#e6edf3",
    },
}

CELL, GAP = 10, 3
STEP = CELL + GAP
LEFT, TOP = 32, 44


def token_for(login: str) -> str:
    key = "TOKEN_" + login.upper().replace("-", "_")
    tok = os.environ.get(key) or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not tok:
        sys.exit(f"No token for {login}: set GH_TOKEN or {key}")
    return tok


def date_range(today: dt.date) -> tuple[dt.date, dt.date]:
    """~52 weeks ending today, starting on a Sunday, spanning < 1 year (API limit)."""
    start = today - dt.timedelta(days=364)
    start += dt.timedelta(days=(6 - start.weekday()) % 7)  # forward to Sunday
    return start, today


def fetch(login: str, start: dt.date, end: dt.date) -> dict[str, int]:
    body = json.dumps({
        "query": QUERY,
        "variables": {
            "login": login,
            "from": f"{start.isoformat()}T00:00:00Z",
            "to": f"{end.isoformat()}T23:59:59Z",
        },
    }).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"bearer {token_for(login)}",
            "Content-Type": "application/json",
            "User-Agent": "merged-contributions",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    if data.get("errors") or not (data.get("data") or {}).get("user"):
        sys.exit(f"{login}: {data.get('errors') or 'user not found'}")
    weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    return {d["date"]: d["contributionCount"] for w in weeks for d in w["contributionDays"]}


def thresholds(counts: list[int]) -> list[int]:
    """Quartile cut points over non-zero days, like GitHub's own calendar."""
    nz = sorted(c for c in counts if c > 0)
    if not nz:
        return [1, 1, 1]
    return [nz[int(len(nz) * q)] for q in (0.25, 0.5, 0.75)]


def level(count: int, cuts: list[int]) -> int:
    if count <= 0:
        return 0
    return 1 + sum(count > c for c in cuts)


def render(per_user: dict[str, dict[str, int]], start: dt.date, end: dt.date, theme: str) -> str:
    t = THEMES[theme]
    days = [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]
    merged = {d.isoformat(): sum(u.get(d.isoformat(), 0) for u in per_user.values()) for d in days}
    cuts = thresholds(list(merged.values()))
    n_weeks = (len(days) + 6) // 7
    width = LEFT + n_weeks * STEP + 8
    height = TOP + 7 * STEP + 30

    totals = {u: sum(c.get(d.isoformat(), 0) for d in days) for u, c in per_user.items()}
    grand = sum(totals.values())
    breakdown = " · ".join(f"{u} {n:,}" for u, n in totals.items())

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">',
        f'<text x="{LEFT}" y="14" font-size="13" font-weight="600" fill="{t["strong"]}">'
        f'{grand:,} contributions in the last year</text>',
        f'<text x="{width - 8}" y="14" font-size="11" text-anchor="end" fill="{t["text"]}">{breakdown}</text>',
    ]

    # Month labels at the first column whose week contains the 1st..7th of a month.
    last_month = None
    for w in range(n_weeks):
        d = start + dt.timedelta(days=7 * w)
        if d.month != last_month and d.day <= 7 and w < n_weeks - 1:
            out.append(f'<text x="{LEFT + w * STEP}" y="{TOP - 8}" font-size="10" fill="{t["text"]}">{d:%b}</text>')
            last_month = d.month
    for row, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        out.append(f'<text x="0" y="{TOP + row * STEP + CELL - 1}" font-size="10" fill="{t["text"]}">{name}</text>')

    for i, d in enumerate(days):
        key = d.isoformat()
        week, row = divmod(i, 7)  # start is a Sunday, so row 0 = Sunday
        parts = ", ".join(f"{u} {c.get(key, 0)}" for u, c in per_user.items())
        out.append(
            f'<rect x="{LEFT + week * STEP}" y="{TOP + row * STEP}" width="{CELL}" height="{CELL}" rx="2" '
            f'fill="{t["levels"][level(merged[key], cuts)]}"><title>{key}: {merged[key]} ({parts})</title></rect>'
        )

    # Legend
    ly = TOP + 7 * STEP + 12
    lx = width - 8 - 5 * STEP - 30
    out.append(f'<text x="{lx - 30}" y="{ly + 9}" font-size="10" fill="{t["text"]}">Less</text>')
    for k, color in enumerate(t["levels"]):
        out.append(f'<rect x="{lx + k * STEP}" y="{ly}" width="{CELL}" height="{CELL}" rx="2" fill="{color}"/>')
    out.append(f'<text x="{lx + 5 * STEP + 4}" y="{ly + 9}" font-size="10" fill="{t["text"]}">More</text>')
    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    users = [u.strip() for u in os.environ.get("USERS", "").split(",") if u.strip()]
    if not users:
        sys.exit("Set USERS, e.g. USERS=alice,bob")
    start, end = date_range(dt.datetime.now(dt.timezone.utc).date())
    per_user = {u: fetch(u, start, end) for u in users}
    out_dir = Path(os.environ.get("OUT_DIR", "assets"))
    out_dir.mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        (out_dir / f"contributions-{theme}.svg").write_text(render(per_user, start, end, theme))
    for u, c in per_user.items():
        print(f"{u}: {sum(c.values())}")


if __name__ == "__main__":
    main()
