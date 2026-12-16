"""Run the agent over every email of one synthetic case, then score it.

    uv run python -m quoting.scripts.run_case --seed 7 [--attachment] [--model claude-sonnet-5-5] [--phoenix]

--attachment: the variant where the shipment details are only in a packing-list PDF.
"""

import argparse
from pathlib import Path

from quoting.agent.driver import run_case, show_event
from quoting.agent.loop import DEFAULT_EFFORT, DEFAULT_MODEL
from quoting.agent.prompts import WORK_EVENT
from quoting.agent.step import EVENT_TOOLS
from quoting.agent.trace import save_case_trace
from quoting.cases.generate import air_revision


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", default=DEFAULT_EFFORT)
    parser.add_argument("--attachment", action="store_true", help="details only in an attached PDF")
    parser.add_argument("--phoenix", action="store_true", help="send spans to Phoenix on localhost:6006")
    args = parser.parse_args()
    if args.phoenix:
        from quoting.agent.telemetry import setup_tracing
        setup_tracing()

    case = air_revision(args.seed, in_attachment=args.attachment)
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
