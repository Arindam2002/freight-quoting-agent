"""Step 9: run the agent over a grid of (model, context mode) on the synthetic cases, then tabulate.

    uv run python -m quoting.scripts.experiment --out runs/experiments/step9 [--plan]
        [--models claude-opus-5-5 claude-sonnet-5-5] [--contexts notebook conversation]
        [--seeds 7 8 9 10 11] [--attachment-seeds 7] [--workers 4]

Each finished run is one line in <out>/results.jsonl, with its trace in <out>/traces/.
Running again with the same --out skips the runs already there, so a stopped grid resumes.
--plan prints the grid and exits; --report redoes the tables and the chart from results.jsonl.
Both are free.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import mean

from quoting.agent.driver import run_case
from quoting.agent.loop import DEFAULT_EFFORT, PRICES
from quoting.agent.step import CONTEXTS
from quoting.agent.trace import save_case_trace
from quoting.cases.generate import air_revision
from quoting.scripts.chart import score_vs_cost_svg


def run_one(case: dict, model: str, context: str, effort: str, out: Path) -> dict:
    row = {"case_id": case["case_id"], "model": model, "context": context, "effort": effort}
    started = time.time()
    try:
        run = run_case(case, model=model, effort=effort, context=context)
    except Exception as exc:                         # one failed run must not stop the grid
        return row | {"error": f"{type(exc).__name__}: {exc}"}
    system, tools = CONTEXTS[context]
    save_case_trace(out / "traces" / f"{case['case_id']}-{context}-{model}", run=run,
                    system=system, tools=tools, effort=effort)
    calls = [c for e in run.events for c in e.result.records]
    return row | {
        "score": run.score.total, "gate_passed": run.score.gate_passed, "parts": run.score.parts,
        "cost": round(run.cost, 4), "seconds": round(time.time() - started, 1),
        "model_calls": len(calls), "tool_calls": sum(e.result.tool_calls for e in run.events),
        "usage": run.usage,
        # The largest single request: what one long conversation does to context size.
        "peak_context": max(c["usage"]["input"] + c["usage"]["cache_write"] + c["usage"]["cache_read"]
                            for c in calls),
        "stops": [e.result.stop for e in run.events if e.result.stop != "end_turn"],
    }


def report(rows: list[dict]) -> str:
    done = [r for r in rows if "error" not in r]
    by_config = defaultdict(list)
    for r in done:
        by_config[(r["model"], r["context"])].append(r)
    lines = ["| model | context | runs | mean score | min | gate | mean cost | model calls "
             "| peak context (tokens) | seconds |", "|---" * 10 + "|"]
    for (model, context), rs in sorted(by_config.items()):
        lines.append(
            f"| {model.removeprefix('claude-')} | {context} | {len(rs)} "
            f"| {mean(r['score'] for r in rs):.1f} | {min(r['score'] for r in rs):.1f} "
            f"| {sum(r['gate_passed'] for r in rs)}/{len(rs)} | ${mean(r['cost'] for r in rs):.3f} "
            f"| {mean(r['model_calls'] for r in rs):.0f} | {mean(r['peak_context'] for r in rs):,.0f} "
            f"| {mean(r['seconds'] for r in rs):.0f} |")

    configs = sorted(by_config)
    cases = sorted({r["case_id"] for r in done})
    scores = {(r["case_id"], r["model"], r["context"]): r for r in done}
    lines += ["", "Score (cost) per case:", "",
              "| case | " + " | ".join(f"{m.removeprefix('claude-')} {c}" for m, c in configs) + " |",
              "|---" * (len(configs) + 1) + "|"]
    for case_id in cases:
        cells = [scores.get((case_id, m, c)) for m, c in configs]
        lines.append(f"| {case_id} | " + " | ".join(
            f"{r['score']:.0f} (${r['cost']:.2f})" if r else "—" for r in cells) + " |")

    failed = [r for r in rows if "error" in r]
    if failed:
        lines += ["", "Failed runs:"] + [f"- {r['case_id']} {r['model']} {r['context']}: {r['error']}"
                                         for r in failed]
    return "\n".join(lines)


def save_report(rows: list[dict], out: Path) -> None:
    table = report(rows)
    (out / "results.md").write_text(table + "\n")
    (out / "score-vs-cost.svg").write_text(score_vs_cost_svg(rows))
    print("\n" + table + f"\n\nWrote {out / 'results.md'} and {out / 'score-vs-cost.svg'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="runs/experiments/step9")
    ap.add_argument("--models", nargs="+", default=["claude-opus-5-5", "claude-sonnet-5-5"],
                    choices=list(PRICES))
    ap.add_argument("--contexts", nargs="+", default=list(CONTEXTS), choices=list(CONTEXTS))
    ap.add_argument("--seeds", nargs="+", type=int, default=[7, 8, 9, 10, 11])
    ap.add_argument("--attachment-seeds", nargs="*", type=int, default=[7])
    ap.add_argument("--effort", default=DEFAULT_EFFORT)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--plan", action="store_true", help="print the grid and stop")
    ap.add_argument("--report", action="store_true", help="redo the tables and chart, then stop")
    args = ap.parse_args()

    out = Path(args.out)
    results = out / "results.jsonl"
    rows = [json.loads(line) for line in results.read_text().splitlines()] if results.exists() else []
    if args.report:
        save_report(rows, out)
        return

    cases = ([air_revision(s) for s in args.seeds]
             + [air_revision(s, in_attachment=True) for s in args.attachment_seeds])
    done = {(r["case_id"], r["model"], r["context"]) for r in rows if "error" not in r}
    jobs = [(case, model, context) for model in args.models for context in args.contexts
            for case in cases if (case["case_id"], model, context) not in done]
    print(f"{len(jobs)} runs to do ({len(done)} already in {results}), {args.workers} at a time")
    for case, model, context in jobs:
        print(f"  {model} · {context} · {case['case_id']}")
    if args.plan or not jobs:
        return

    out.mkdir(parents=True, exist_ok=True)
    spent = 0.0
    with ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(run_one, case, model, context, args.effort, out)
                   for case, model, context in jobs]
        for n, future in enumerate(as_completed(futures), 1):
            row = future.result()                   # written here, in the main thread only
            with results.open("a") as f:
                f.write(json.dumps(row) + "\n")
            rows.append(row)
            spent += row.get("cost", 0)
            outcome = row.get("error") or f"{row['score']:.0f}, ${row['cost']:.3f}, {row['seconds']:.0f}s"
            print(f"[{n}/{len(jobs)}] {row['model']} · {row['context']} · {row['case_id']}: "
                  f"{outcome}   (spent so far ${spent:.2f})", flush=True)

    save_report(rows, out)


if __name__ == "__main__":
    main()
