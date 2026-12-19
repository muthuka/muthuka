#!/usr/bin/env python3
"""Generate light and dark contribution-graph SVGs from GitHub's public calendar."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

USERNAME = os.environ.get("CONTRIBUTION_USERNAME", "muthuka")
DAYS = 31
ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = ROOT / "assets"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""

THEMES = {
    "light": {
        "bg": "#ffffff",
        "text": "#24292f",
        "muted": "#57606a",
        "grid": "#d0d7de",
        "line": "#1a7f37",
        "area": "#1a7f37",
        "area_opacity": "0.16",
        "point": "#1a7f37",
        "point_stroke": "#ffffff",
    },
    "dark": {
        "bg": "#0d1117",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "grid": "#30363d",
        "line": "#3fb950",
        "area": "#3fb950",
        "area_opacity": "0.20",
        "point": "#3fb950",
        "point_stroke": "#0d1117",
    },
}


def github_token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    try:
        token = subprocess.check_output(
            ["gh", "auth", "token"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return token or None


def fetch_contribution_days(username: str) -> list[dict]:
    payload = json.dumps(
        {"query": GRAPHQL_QUERY, "variables": {"login": username}}
    ).encode()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "muthuka-contribution-graph",
        "Accept": "application/json",
    }
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(
        "https://api.github.com/graphql", data=payload, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise SystemExit(f"GitHub GraphQL request failed ({exc.code}): {detail}") from exc

    if body.get("errors"):
        raise SystemExit(f"GitHub GraphQL errors: {body['errors']}")

    user = (body.get("data") or {}).get("user")
    if not user:
        raise SystemExit(f"GitHub user not found: {username}")

    days: list[dict] = []
    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    for week in weeks:
        days.extend(week["contributionDays"])
    if not days:
        raise SystemExit("GitHub returned an empty contribution calendar")
    return days[-DAYS:]


def nice_axis_max(max_value: int) -> tuple[int, int]:
    if max_value <= 0:
        return 1, 1
    raw_step = max_value / 4
    magnitude = 10 ** math.floor(math.log10(raw_step))
    step = magnitude
    for candidate in (1, 2, 5, 10):
        step = candidate * magnitude
        if step >= raw_step:
            break
    step = max(1, int(step))
    axis_max = int(math.ceil(max_value / step) * step)
    return axis_max, step


def svg_for_theme(days: list[dict], theme_name: str) -> str:
    theme = THEMES[theme_name]
    width, height = 880, 320
    left, right, top, bottom = 52, 24, 48, 52
    plot_w = width - left - right
    plot_h = height - top - bottom

    counts = [int(day["contributionCount"]) for day in days]
    dates = [datetime.strptime(day["date"], "%Y-%m-%d").date() for day in days]
    total = sum(counts)
    axis_max, step = nice_axis_max(max(counts) if counts else 0)

    def x_at(index: int) -> float:
        if len(days) == 1:
            return left + plot_w / 2
        return left + (plot_w * index / (len(days) - 1))

    def y_at(value: int) -> float:
        return top + plot_h - (plot_h * value / axis_max)

    points = [(x_at(i), y_at(count)) for i, count in enumerate(counts)]
    line_d = " ".join(
        f"{'M' if i == 0 else 'L'}{x:.2f},{y:.2f}" for i, (x, y) in enumerate(points)
    )
    area_d = (
        f"M{points[0][0]:.2f},{top + plot_h:.2f} "
        + " ".join(f"L{x:.2f},{y:.2f}" for x, y in points)
        + f" L{points[-1][0]:.2f},{top + plot_h:.2f} Z"
    )

    grid_lines = []
    y_labels = []
    tick = 0
    while tick <= axis_max:
        y = y_at(tick)
        grid_lines.append(
            f'<line x1="{left}" y1="{y:.2f}" x2="{left + plot_w}" y2="{y:.2f}" '
            f'stroke="{theme["grid"]}" stroke-width="1"/>'
        )
        y_labels.append(
            f'<text x="{left - 10}" y="{y + 4:.2f}" text-anchor="end" '
            f'fill="{theme["muted"]}" font-size="11">{tick}</text>'
        )
        tick += step

    x_labels = []
    last_month = None
    for i, day in enumerate(dates):
        show = i == 0 or i == len(dates) - 1 or i % 5 == 0 or day.month != last_month
        last_month = day.month
        if not show:
            continue
        label = day.strftime("%b %-d") if i == 0 or day.day == 1 else day.strftime("%-d")
        x_labels.append(
            f'<text x="{x_at(i):.2f}" y="{height - 22}" text-anchor="middle" '
            f'fill="{theme["muted"]}" font-size="11">{escape(label)}</text>'
        )

    circles = []
    for (x, y), count in zip(points, counts):
        if count <= 0:
            continue
        circles.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.2" fill="{theme["point"]}" '
            f'stroke="{theme["point_stroke"]}" stroke-width="1.4"/>'
        )

    start = dates[0].isoformat()
    end = dates[-1].isoformat()
    subtitle = f"{total} contribution{'s' if total != 1 else ''} · {start} to {end}"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
  <title id="title">Contribution Graph</title>
  <desc id="desc">{escape(subtitle)}</desc>
  <rect width="100%" height="100%" fill="{theme["bg"]}"/>
  <text x="{left}" y="28" fill="{theme["text"]}" font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif" font-size="16" font-weight="600">Last {len(days)} days</text>
  <text x="{width - right}" y="28" text-anchor="end" fill="{theme["muted"]}" font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif" font-size="12">{escape(subtitle)}</text>
  <g font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif">
    {''.join(grid_lines)}
    {''.join(y_labels)}
    <path d="{area_d}" fill="{theme["area"]}" fill-opacity="{theme["area_opacity"]}"/>
    <path d="{line_d}" fill="none" stroke="{theme["line"]}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>
    {''.join(circles)}
    {''.join(x_labels)}
  </g>
</svg>
"""


def validate_svg(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "<svg" not in text or "</svg>" not in text:
        raise SystemExit(f"{path} is not a valid SVG document")
    lowered = text.lower()
    for marker in ("payment required", "deployment_disabled", "rate limit"):
        if marker in lowered:
            raise SystemExit(f"{path} contains an error marker: {marker}")


def main() -> None:
    days = fetch_contribution_days(USERNAME)
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    for theme_name in THEMES:
        path = ASSET_DIR / f"contribution-graph-{theme_name}.svg"
        path.write_text(svg_for_theme(days, theme_name), encoding="utf-8")
        validate_svg(path)
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        sys.exit(0)
