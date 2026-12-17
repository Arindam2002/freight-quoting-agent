"""Score against cost for the step 9 grid, as a self-contained SVG (renders in a GitHub README).

One small dot per run, one large dot per (model, context) average, labelled with its score and cost;
runs that failed the gate are named. Colour is the model; a filled dot is notebook mode, a hollow
ring is conversation mode. In a browser, hovering a dot shows its case.
"""

from __future__ import annotations

from collections import defaultdict
from html import escape
from statistics import mean

W, H = 720, 500
LEFT, RIGHT, TOP, BOTTOM = 64, 24, 100, 56          # plot margins
MAX_COST, MAX_SCORE = 0.8, 100
SERIES = {"claude-opus-5-5": ("Opus 5.5", 1), "claude-sonnet-5-5": ("Sonnet 5.5", 2)}

STYLE = """
svg { --surface: #ffffff; --text: #191919; --muted: #666666; --grid: #e6e6e6;
      --s1: #257de0; --s2: #f47230; font-family: system-ui, sans-serif; }
@media (prefers-color-scheme: dark) {
  svg { --surface: #191919; --text: #efefef; --muted: #9c9c9c; --grid: #333333;
        --s1: #338ced; --s2: #e76624; }
}
.bg { fill: var(--surface); }
.grid { stroke: var(--grid); stroke-width: 1; }
.axis, .label { fill: var(--muted); font-size: 12px; }
.title { fill: var(--text); font-size: 15px; font-weight: 600; }
.name { fill: var(--text); font-size: 12px; font-weight: 600; }
.s1 { --c: var(--s1); } .s2 { --c: var(--s2); }
.run { stroke-width: 1.5; opacity: 0.55; }
.avg { stroke-width: 2.5; }
.notebook { fill: var(--c); stroke: var(--surface); }
.conversation { fill: var(--surface); stroke: var(--c); }
"""


def x(cost: float) -> float:
    return LEFT + cost / MAX_COST * (W - LEFT - RIGHT)


def y(score: float) -> float:
    return TOP + (1 - score / MAX_SCORE) * (H - TOP - BOTTOM)


def _overlap(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def dot(cx: float, cy: float, r: float, cls: str, tip: str) -> str:
    return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" class="{cls}"><title>{escape(tip)}</title></circle>'


def score_vs_cost_svg(rows: list[dict]) -> str:
    done = [r for r in rows if "error" not in r and r["model"] in SERIES]
    by_config = defaultdict(list)
    for r in done:
        by_config[(r["model"], r["context"])].append(r)

    parts = [f'<rect class="bg" width="{W}" height="{H}"/>',
             f'<text class="title" x="{LEFT}" y="24">Score against cost per run '
             f'({len(done)} runs on {len({r["case_id"] for r in done})} synthetic cases)</text>']
    for score in range(0, 101, 25):
        parts += [f'<line class="grid" x1="{LEFT}" x2="{W - RIGHT}" y1="{y(score)}" y2="{y(score)}"/>',
                  f'<text class="axis" x="{LEFT - 8}" y="{y(score) + 4}" text-anchor="end">{score}</text>']
    for i in range(5):
        cost = i * 0.2
        parts.append(f'<text class="axis" x="{x(cost)}" y="{H - BOTTOM + 18}" '
                     f'text-anchor="middle">${cost:.2f}</text>')
    parts += [f'<text class="label" x="{(LEFT + W - RIGHT) / 2}" y="{H - 14}" text-anchor="middle">'
              f'cost per run (USD)</text>',
              f'<text class="label" transform="translate(18 {(TOP + H - BOTTOM) / 2}) rotate(-90)" '
              f'text-anchor="middle">score /100</text>']

    for r in done:
        name, slot = SERIES[r["model"]]
        parts.append(dot(x(r["cost"]), y(r["score"]), 4, f"run s{slot} {r['context']}",
                         f"{r['case_id']} · {name} · {r['context']}: {r['score']:.0f}, ${r['cost']:.2f}"))
        if not r["gate_passed"]:                    # a failed gate is the story: name it on the chart
            parts.append(f'<text class="label" x="{x(r["cost"]) + 9:.1f}" y="{y(r["score"]) - 6:.1f}">'
                         f'{name} {r["context"]}, {r["case_id"]}: {r["score"]:.0f}, gate failed</text>')

    # Averages, labelled directly: each label takes the first side (right, above, below, left)
    # that stays in the plot and clears every dot and every label already placed.
    averages = [(mean(r["cost"] for r in rs), mean(r["score"] for r in rs), model, context)
                for (model, context), rs in by_config.items()]
    taken = ([(x(c) - 9, y(s) - 9, x(c) + 9, y(s) + 9) for c, s, _, _ in averages]
             + [(x(r["cost"]) - 5, y(r["score"]) - 5, x(r["cost"]) + 5, y(r["score"]) + 5) for r in done])
    for cost, score, model, context in sorted(averages, key=lambda a: -a[1]):
        name, slot = SERIES[model]
        cx, cy = x(cost), y(score)
        parts.append(dot(cx, cy, 7, f"avg s{slot} {context}",
                         f"{name} · {context} average: {score:.1f}, ${cost:.3f}"))
        label = f"{name} {context}: {score:.1f}, ${cost:.2f}"
        box_w, box_h = 7.2 * len(label), 16
        # (text-anchor, box left, box top): right, above, below, left, above-left, below-left.
        candidates = [("start", cx + 11, cy - 8), ("middle", cx - box_w / 2, cy - 28),
                      ("middle", cx - box_w / 2, cy + 12), ("end", cx - 11 - box_w, cy - 8),
                      ("end", cx - 6 - box_w, cy - 28), ("end", cx - 6 - box_w, cy + 12)]
        for anchor, bx, by in candidates:   # if none fits, the last candidate is used
            box = (bx, by, bx + box_w, by + box_h)
            inside = LEFT <= bx and bx + box_w <= W - RIGHT and TOP - 40 <= by and by + box_h <= H - BOTTOM
            if inside and not any(_overlap(box, t) for t in taken):
                break
        taken.append(box)
        tx = {"start": bx, "middle": bx + box_w / 2, "end": bx + box_w}[anchor]
        parts.append(f'<text class="name" x="{tx:.1f}" y="{by + 12:.1f}" '
                     f'text-anchor="{anchor}">{label}</text>')

    # Legend for the dot shape: colour is already named in every label.
    parts += [dot(LEFT + 5, 46, 5, "avg s1 notebook", "notebook"),
              f'<text class="label" x="{LEFT + 15}" y="50">notebook</text>',
              dot(LEFT + 95, 46, 5, "avg s1 conversation", "conversation"),
              f'<text class="label" x="{LEFT + 105}" y="50">conversation</text>',
              f'<text class="label" x="{LEFT + 200}" y="50">'
              'small dots: single runs · large: average score and cost per run</text>']

    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'role="img" aria-label="Score against cost per run for each model and context mode">'
            f"<style>{STYLE}</style>" + "".join(parts) + "</svg>\n")
