"""Step 3: run the agent on event 0 of one case and ask which suppliers to approach.

    uv run python -m quoting.scripts.ask_suppliers --seed 7
"""

import argparse
import json
from pathlib import Path

from quoting.agent.loop import run_agent
from quoting.agent.prompts import FIND_SUPPLIERS
from quoting.agent.tools import READ_TOOLS
from quoting.agent.trace import save_trace
from quoting.cases.generate import air_revision
from quoting.world.fake import FakeWorld


def show_tool(name: str, args: dict, output: str, is_error: bool) -> None:
    result = json.loads(output)
    if is_error:
        summary = f"ERROR {result['error']}"
    elif name == "search_mail":
        items = result["history"]["items"] + result["released_events"]
        summary = f"{len(items)} hits: " + ", ".join(f"{m['id']} {m['from_email']}" for m in items[:4])
    elif name == "read_mail":
        summary = f"{result['envelope']['from_email']} | {result['envelope']['subject'][:50]}"
    else:
        summary = f"{len(result['items'])} emails in thread"
    print(f"  → {name}({json.dumps(args)})\n      {summary[:150]}")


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
    world = FakeWorld(case)
    me = world.who_am_i()
    event = world.next_event()

    user = (f"Who we are: {json.dumps(me['actor'])}\n"
            f"Business clock: {me['business_clock']}\n\n"
            f"New email (event {event['event']['id']}):\n{json.dumps(event['current_mail'], indent=1)}")

    print(f"Case {case['case_id']} — event {event['event']['id']}: {event['event']['subject']}\n")
    result = run_agent(world, FIND_SUPPLIERS, user, READ_TOOLS, model=args.model,
                       effort=args.effort, on_tool=show_tool,
                       name=f"find_suppliers {case['case_id']}")

    print("\n" + "=" * 70 + "\n" + result.answer + "\n" + "=" * 70)
    u = result.usage
    print(f"stop={result.stop}  tool calls={result.tool_calls}  model calls={u.calls}")
    print(f"tokens: input {u.input:,}  cache write {u.cache_write:,}  cache read {u.cache_read:,}  "
          f"output {u.output:,}  →  ${u.cost(args.model):.3f}")

    html = save_trace(Path("traces") / f"{case['case_id']}-{args.model}",
                      meta={"case_id": case["case_id"], "title": "Step 3: which suppliers to ask",
                            "effort": args.effort},
                      system=FIND_SUPPLIERS, tools=READ_TOOLS, user=user, result=result, model=args.model)
    print(f"trace: {html}   (open it with: open {html})")

    # Compare with the answer key (we read it only here, after the run).
    truth = {s["email"] for s in case["answer"]["suppliers"]}
    named = {e for e in truth | set(case["answer"]["decoy_emails"]) if e in result.answer}
    print(f"\nteam asked: {sorted(truth)}")
    print(f"mentioned by agent: right {sorted(named & truth)}, "
          f"decoys {sorted(named & set(case['answer']['decoy_emails']))} (may be in the 'rejected' list)")


if __name__ == "__main__":
    main()
