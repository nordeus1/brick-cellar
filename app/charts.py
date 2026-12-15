"""Tiny dependency-free SVG line charts."""
from datetime import date

from markupsafe import Markup, escape


def line_chart(points: list[tuple[date, float]], unit: str = "", width: int = 640, height: int = 180) -> Markup:
    """points: (day, value) oldest first. Renders an area/line chart with min/max/first/last labels."""
    if len(points) < 2:
        return Markup('<p class="muted">Not enough data yet. The chart appears after a second daily price refresh.</p>')
    xs = [p[0].toordinal() for p in points]
    ys = [p[1] for p in points]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    pad = (y1 - y0) * 0.1 or max(abs(y1) * 0.05, 1)
    y0, y1 = y0 - pad, y1 + pad
    left, right, top, bottom = 8, 8, 14, 22
    w, h = width - left - right, height - top - bottom

    def px(x): return left + (x - x0) / ((x1 - x0) or 1) * w
    def py(y): return top + (1 - (y - y0) / ((y1 - y0) or 1)) * h

    coords = " ".join(f"{px(x):.1f},{py(y):.1f}" for x, y in zip(xs, ys))
    area = f"{px(x0):.1f},{top + h} {coords} {px(x1):.1f},{top + h}"
    hi, lo = max(ys), min(ys)
    ihi, ilo = ys.index(hi), ys.index(lo)
    first, last = points[0], points[-1]
    unit = f" {escape(unit)}" if unit else ""
    return Markup(
        f'<svg viewBox="0 0 {width} {height}" role="img" class="chart" style="width:100%;height:auto">'
        f'<polygon points="{area}" fill="var(--accent)" opacity=".12"/>'
        f'<polyline points="{coords}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/>'
        f'<circle cx="{px(xs[ihi]):.1f}" cy="{py(hi):.1f}" r="3" fill="var(--accent)"/>'
        f'<circle cx="{px(xs[ilo]):.1f}" cy="{py(lo):.1f}" r="3" fill="var(--accent)"/>'
        f'<text x="{left}" y="{height - 6}" font-size="11" fill="currentColor" opacity=".7">{first[0]:%Y-%m-%d}</text>'
        f'<text x="{width - right}" y="{height - 6}" font-size="11" text-anchor="end" fill="currentColor" opacity=".7">{last[0]:%Y-%m-%d}</text>'
        f'<text x="{left}" y="11" font-size="11" fill="currentColor" opacity=".7">max {hi:,.2f}{unit} · min {lo:,.2f}{unit} · now {last[1]:,.2f}{unit}</text>'
        f'</svg>')
