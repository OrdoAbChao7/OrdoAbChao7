#!/usr/bin/env python3
"""Render the token-usage snapshot as static SVGs for the GitHub profile README.

The blog (OrdoAbChao7/personal-blog) publishes `data/usage.json`; GitHub cannot run
its Astro chart, so this script re-renders the same numbers as plain SVG:
  - assets/usage-card-{light,dark}.svg      headline stats + last 30 days
  - assets/usage-heatmap-{light,dark}.svg   53-week daily heatmap

Usage:
    python scripts/render_usage.py                    # fetch the published snapshot
    python scripts/render_usage.py --source local.json
    python scripts/render_usage.py --source https://...
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets"
DEFAULT_SOURCE = "https://ordoabchao7.github.io/personal-blog/data/usage.json"
USER_AGENT = "OrdoAbChao7-profile-usage-chart/1.0"

MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"

THEMES = {
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "text": "#1f2328",
        "muted": "#656d76",
        "grid": "#eaeef2",
        "accent": "#0078d7",
        "bar": "#0078d7",
        "levels": ["#eaeef2", "#c6e0f7", "#8ec2ee", "#3f97dd", "#0b63b0"],
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "grid": "#21262d",
        "accent": "#2f9bff",
        "bar": "#2f9bff",
        "levels": ["#21262d", "#0d3a5c", "#125a8f", "#2286c9", "#4fb0f7"],
    },
}


# ---------------------------------------------------------------- formatting


def compact(value: float) -> str:
    for unit, size in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(value) >= size:
            scaled = value / size
            digits = 2 if scaled < 10 else 1
            return f"{scaled:.{digits}f}".rstrip("0").rstrip(".") + unit
    return f"{value:.0f}"


def integer(value: float) -> str:
    return f"{int(round(value)):,}"


def money(value: str | float) -> str:
    return f"${float(value):,.2f}"


def esc(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


# ------------------------------------------------------------------- series


def load(source: str) -> dict:
    if source.startswith(("http://", "https://")):
        request = urllib.request.Request(source, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    return json.loads(Path(source).read_text(encoding="utf-8"))


def series(snapshot: dict) -> dict:
    generated = snapshot["generatedAt"][:10]
    today = date.fromisoformat(generated)
    by_date = {day["date"]: day for day in snapshot.get("daily", [])}

    last30 = []
    for offset in range(29, -1, -1):
        key = (today - timedelta(days=offset)).isoformat()
        last30.append({"date": key, "tokens": by_date.get(key, {}).get("totalTokens", 0)})

    # 53 whole weeks ending on the Sunday of the snapshot week (mirrors src/lib/usage.ts).
    end = today + timedelta(days=(6 - today.weekday()) % 7)
    start = end - timedelta(days=370)
    days = []
    for index in range(371):
        current = start + timedelta(days=index)
        entry = by_date.get(current.isoformat(), {})
        days.append(
            {
                "date": current,
                "tokens": entry.get("totalTokens", 0),
                "requests": entry.get("requests", 0),
                "future": current > today,
            }
        )
    active = sorted(day["tokens"] for day in days if day["tokens"])
    thresholds = [active[int((len(active) - 1) * q)] if active else 0 for q in (0.25, 0.5, 0.75)]
    for day in days:
        day["level"] = 0 if day["tokens"] == 0 else 1 + sum(day["tokens"] > t for t in thresholds)

    return {
        "generated": generated,
        "stamp": snapshot["generatedAt"][:16].replace("T", " "),
        "summary": snapshot["summary"],
        "last30": last30,
        "sum30": sum(day["tokens"] for day in last30),
        "days": days,
        "range": (start.isoformat(), today.isoformat()),
    }


# --------------------------------------------------------------------- card


def card_svg(data: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    width, height = 880, 244
    left, right = 26, width - 26
    summary = data["summary"]
    cache_hit = summary.get("cacheHitRate") or 0

    stats = [
        ("TOTAL TOKENS", compact(summary.get("totalTokens", 0))),
        ("REQUESTS", integer(summary.get("requests", 0))),
        ("CACHE HIT", f"{cache_hit * 100:.1f}%"),
        ("EST. COST", money(summary.get("estimatedCostUsd", 0))),
    ]
    column = (right - left) / len(stats)

    # Bars: linear normalisation to the 30-day peak, like the blog chart.
    bars_top, bars_bottom = 168, 210
    plot_width = right - left
    gap = 5.0
    bar_width = (plot_width - gap * (len(data["last30"]) - 1)) / len(data["last30"])
    peak = max(1, max(day["tokens"] for day in data["last30"]))

    parts: list[str] = []
    for index, day in enumerate(data["last30"]):
        if day["tokens"] <= 0:
            continue
        bar_height = max(2.0, day["tokens"] / peak * (bars_bottom - bars_top))
        x = left + index * (bar_width + gap)
        y = bars_bottom - bar_height
        parts.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_width:.2f}" height="{bar_height:.2f}" '
            f'rx="2" fill="{t["bar"]}" fill-opacity="0.78"><title>{day["date"]}: '
            f'{integer(day["tokens"])} tokens</title></rect>'
        )

    stat_nodes = []
    for index, (label, value) in enumerate(stats):
        x = left + column * index
        stat_nodes.append(
            f'<text x="{x:.1f}" y="80" font-family="{SANS}" font-size="10.5" font-weight="600" '
            f'letter-spacing="0.9" fill="{t["muted"]}">{label}</text>'
            f'<text x="{x:.1f}" y="112" font-family="{MONO}" font-size="26" font-weight="600" '
            f'fill="{t["text"]}">{value}</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="usageCardTitle usageCardDesc">
  <title id="usageCardTitle">Token usage: {compact(summary.get("totalTokens", 0))} tokens across {integer(summary.get("requests", 0))} requests</title>
  <desc id="usageCardDesc">Cumulative AI token usage, cache hit rate, estimated cost, and the last 30 days of daily tokens.</desc>
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" fill="{t["bg"]}" stroke="{t["border"]}"/>
  <text x="{left}" y="36" font-family="{SANS}" font-size="11" font-weight="700" letter-spacing="1.8" fill="{t["muted"]}">TOKEN USAGE</text>
  <text x="{right}" y="36" text-anchor="end" font-family="{MONO}" font-size="11" fill="{t["muted"]}">updated {data["stamp"]} · UTC+8</text>
  {"".join(stat_nodes)}
  <line x1="{left}" y1="136" x2="{right}" y2="136" stroke="{t["grid"]}"/>
  <text x="{left}" y="158" font-family="{SANS}" font-size="10.5" font-weight="600" letter-spacing="0.9" fill="{t["muted"]}">LAST 30 DAYS</text>
  <text x="{right}" y="158" text-anchor="end" font-family="{MONO}" font-size="10.5" fill="{t["muted"]}">{compact(data["sum30"])} tokens</text>
  {"".join(parts)}
  <line x1="{left}" y1="210" x2="{right}" y2="210" stroke="{t["grid"]}"/>
  <text x="{left}" y="228" font-family="{MONO}" font-size="9.5" fill="{t["muted"]}">{data["last30"][0]["date"]}</text>
  <text x="{right}" y="228" text-anchor="end" font-family="{MONO}" font-size="9.5" fill="{t["muted"]}">{data["last30"][-1]["date"]}</text>
</svg>
'''


# ------------------------------------------------------------------ heatmap


def heatmap_svg(data: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    width, height = 880, 186
    left = 26
    cell, gap = 10.0, 3.2
    weeks = 53
    grid_width = weeks * (cell + gap) - gap
    offset = left + (width - 2 * left - grid_width) / 2
    months_top, grid_top = 52, 60

    cells: list[str] = []
    month_labels: list[str] = []
    previous_month = None
    for week in range(weeks):
        for weekday in range(7):
            index = week * 7 + weekday
            if index >= len(data["days"]):
                continue
            day = data["days"][index]
            if day["future"]:
                continue
            x = offset + week * (cell + gap)
            y = grid_top + weekday * (cell + gap)
            cells.append(
                f'<rect x="{x:.2f}" y="{y:.2f}" width="{cell}" height="{cell}" rx="2.5" '
                f'fill="{t["levels"][day["level"]]}"><title>{day["date"].isoformat()}: '
                f'{integer(day["tokens"])} tokens · {integer(day["requests"])} requests</title></rect>'
            )
        first = data["days"][week * 7]["date"]
        if first.month != previous_month:
            month_labels.append(
                f'<text x="{offset + week * (cell + gap):.1f}" y="{months_top}" font-family="{MONO}" '
                f'font-size="9.5" fill="{t["muted"]}">{first.strftime("%b")}</text>'
            )
            previous_month = first.month

    legend_right = width - 26
    swatch_width = len(t["levels"]) * (cell + 2) - 2
    swatch_start = legend_right - 34 - swatch_width
    swatches = [
        f'<rect x="{swatch_start + step * (cell + 2):.1f}" y="163" width="{cell}" height="{cell}" rx="2.5" fill="{color}"/>'
        for step, color in enumerate(t["levels"])
    ]

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="usageHeatTitle usageHeatDesc">
  <title id="usageHeatTitle">Daily token usage over the last 53 weeks</title>
  <desc id="usageHeatDesc">Heatmap of daily AI token usage from {data["range"][0]} to {data["range"][1]}, darker cells mean more tokens.</desc>
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" fill="{t["bg"]}" stroke="{t["border"]}"/>
  <text x="{left}" y="30" font-family="{SANS}" font-size="11" font-weight="700" letter-spacing="1.8" fill="{t["muted"]}">DAILY ACTIVITY</text>
  <text x="{width - 26}" y="30" text-anchor="end" font-family="{MONO}" font-size="11" fill="{t["muted"]}">53 weeks · {data["range"][0]} → {data["range"][1]}</text>
  {"".join(month_labels)}
  {"".join(cells)}
  <text x="{swatch_start - 6:.1f}" y="171" text-anchor="end" font-family="{SANS}" font-size="10" fill="{t["muted"]}">less</text>
  {"".join(swatches)}
  <text x="{swatch_start + swatch_width + 6:.1f}" y="171" font-family="{SANS}" font-size="10" fill="{t["muted"]}">more</text>
</svg>
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="usage.json URL or local path")
    parser.add_argument("--out-dir", default=str(OUT_DIR), help="output directory")
    parser.add_argument("--allow-stale", action="store_true", help="keep existing files if the fetch fails")
    args = parser.parse_args()

    try:
        snapshot = load(args.source)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as error:
        print(f"error: could not read {args.source}: {error}", file=sys.stderr)
        return 0 if args.allow_stale else 1

    if snapshot.get("schemaVersion", 0) < 4 or "daily" not in snapshot:
        print("error: unexpected usage.json schema", file=sys.stderr)
        return 1

    data = series(snapshot)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    written = []
    for theme_name in THEMES:
        for name, render in (("usage-card", card_svg), ("usage-heatmap", heatmap_svg)):
            path = out / f"{name}-{theme_name}.svg"
            path.write_text(render(data, theme_name), encoding="utf-8")
            written.append(path)

    for path in written:
        print(f"wrote {path.relative_to(ROOT)}")
    print(
        f"snapshot {data['stamp']} UTC+8 · {compact(data['summary']['totalTokens'])} tokens · "
        f"{integer(data['summary']['requests'])} requests"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
