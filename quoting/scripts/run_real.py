"""Run the agent on a forwarder_bench MCP server: the real case. No answer key, no checker.

Inside Harbor's container this is started by quoting/harbor/agent.py. It can also run on the
host against the LogiBench server started locally (see plans/progress.md).

    python -m quoting.scripts.run_real --out /logs/agent [--dry-run]
        MCP_URL, MCP_HEADERS (JSON) and ANTHROPIC_API_KEY come from the environment.

--dry-run: connect, check identity, list tools, try the supplier directory, release the first
email and download its attachments (types and sizes only), and stop. No model calls, so it is
free. The first email is left open, so only dry-run a fresh world (each Harbor trial is one).

Writes to --out:
  case.html / case.json / case.responses.json   the trace viewer and raw data
  summary.md                                     what was done, drafts, open questions, cost
  usage.json                                     token and cost totals, for Harbor's result
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from quoting.agent.attachments import KINDS
from quoting.agent.directory import handle_directory
from quoting.agent.driver import run_events, show_event
from quoting.agent.loop import DEFAULT_EFFORT, DEFAULT_MODEL, PRICES
from quoting.agent.prompts import WORK_EVENT
from quoting.agent.step import EVENT_TOOLS
from quoting.agent.trace import save_case_trace
from quoting.world.mcp_world import McpWorld


def identity_problem(me: dict, instruction: str) -> str | None:
    """The task says: if the organization disagrees with the brief, report it and stop."""
    org = me.get("actor", {}).get("organization", "")
    if not org:
        return f"who_am_i returned no organization: {json.dumps(me)[:300]}"
    if instruction and org.casefold() not in instruction.casefold():
        return f"who_am_i says we are {org!r}, which the task brief does not name"
    return None


def summary(run, me: dict, seconds: float) -> str:
    lines = [f"# Run summary: {me['actor']['organization']}", "",
             f"Model {run.model}. {len(run.events)} events in {seconds / 60:.1f} min, "
             f"${run.cost:.2f}. Drafts are saved in the service; nothing was sent.", "",
             "## Events"]
    for e in run.events:
        lines.append(f"- **{e.event['id']}** {e.event['from_email']}: {e.event['subject'][:70]}")
        lines += [f"  - draft `{d['id']}` from {d['from']} to {', '.join(d['to'])}: {d['subject'][:60]}"
                  for d in e.drafts]
        lines.append(f"  - note: {e.note}")
    lines += ["", "## Final notebook (what the agent believes, with sources)", "",
              "```", run.notebook.render(), "```", "",
              "Open questions and pending approvals are the OPEN lines above. Nothing has been "
              "sent, booked or approved: every action is a draft awaiting a colleague."]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.environ.get("MCP_URL"))
    ap.add_argument("--model", default=DEFAULT_MODEL, choices=list(PRICES))
    ap.add_argument("--effort", default=DEFAULT_EFFORT)
    ap.add_argument("--out", default="traces/real")
    ap.add_argument("--instruction-file", help="the task brief, to check our identity against")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--terms", nargs="*", default=[], help="dry run: directory terms to try")
    args = ap.parse_args()
    if not args.url:
        ap.error("give --url or set MCP_URL")
    headers = json.loads(os.environ.get("MCP_HEADERS", "{}"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    instruction = Path(args.instruction_file).read_text() if args.instruction_file else ""
    with McpWorld(args.url, headers=headers) as world:
        me = world.who_am_i()
        problem = identity_problem(me, instruction)
        if problem:
            (out / "summary.md").write_text(f"# Stopped before acting\n\n{problem}\n")
            print("STOPPED:", problem)
            return 2
        actor = me["actor"]
        print(f"connected as {actor['organization']} ({len(actor['available_senders'])} senders); "
              f"tools: {', '.join(world.tool_names())}")

        if args.dry_run:
            print("drafts so far:", len(world.list_drafts()["items"]))
            if args.terms:
                started = time.time()
                result, _ = handle_directory(world, {"terms": args.terms})
                print(f"directory {args.terms}: {len(result.get('suppliers', []))} suppliers in "
                      f"{time.time() - started:.1f}s, {len(json.dumps(result))} chars",
                      result.get("error", ""))
            first = world.next_event()["event"]["id"]
            docs = world.list_documents(first, limit=50)
            print(f"first email: {len(docs.get('items', []))} attachments listed", docs.get("error", ""))
            for d in docs.get("items", []):          # types and sizes only, never contents
                got = world.download_document(d["id"])
                if "error" in got:
                    print(f"  {d['id']}: {got['error']}")
                    continue
                kind = next((t for magic, _, t, _ in KINDS if got["data"].startswith(magic)),
                            "unsupported type")
                print(f"  {d['id']}: {len(got['data'])} bytes, hash ok, {kind}")
            return 0

        started = time.time()
        run = run_events(world, "real", model=args.model, effort=args.effort,
                         on_event=show_event(args.model))
        seconds = time.time() - started

    html = save_case_trace(out / "case", run=run, system=WORK_EVENT, tools=EVENT_TOOLS,
                           effort=args.effort)
    text = summary(run, me, seconds)
    (out / "summary.md").write_text(text)
    (out / "usage.json").write_text(json.dumps({"cost": run.cost, **run.usage}))
    print("\n" + text + f"\n\ntrace: {html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
