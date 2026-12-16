"""Step 4: run the agent over every email of one case, then score it.

    uv run python -m quoting.scripts.run_case --seed 7 [--model claude-sonnet-5-5] [--phoenix]
"""

import argparse
from pathlib import Path

from quoting.agent.driver import run_case
from quoting.agent.prompts import WORK_EVENT
from quoting.agent.step import EVENT_TOOLS, EventResult
from quoting.agent.trace import save_case_trace
from quoting.cases.generate import air_revision


def show_event(model: str):
    def show(e: EventResult) -> None:
        ev, r = e.event, e.result
        print(f"\n{ev['id']}  {ev['from_email']} — {ev['subject'][:60]}")
        print(f"   {r.usage.calls} model calls, {r.tool_calls} tool calls, "
              f"${r.usage.cost(model):.3f}, stop={r.stop}")
        for c in e.changes:
            print(f"   notebook: {c}")
        for d in e.drafts:
            print(f"   draft {d['id']}: {d['from']} → {', '.join(d['to'])} | {d['subject'][:50]}")
        print(f"   note: {e.note[:160]}")
    return show


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--model", default="claude-opus-5-5")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--phoenix", action="store_true", help="send spans to Phoenix on localhost:6006")
    args = parser.parse_args()
    if args.phoenix:
        from quoting.agent.telemetry import setup_tracing
        setup_tracing()

    case = air_revision(args.seed)
    print(f"Case {case['case_id']}: {len(case['events'])} emails to work, "
          f"{len(case['history'])} in history")
    run = run_case(case, model=args.model, effort=args.effort, on_event=show_event(args.model))

    print("\n" + "=" * 70 + f"\n{run.score}\n" + "=" * 70)
    print(f"total cost ${run.cost:.3f} over {len(run.events)} events")
    print("\nfinal notebook:\n" + run.notebook.render())

    html = save_case_trace(Path("traces") / f"{case['case_id']}-case-{args.model}", run=run,
                           system=WORK_EVENT, tools=EVENT_TOOLS, effort=args.effort)
    print(f"\ntrace: {html}   (open it with: open {html})")


if __name__ == "__main__":
    main()
