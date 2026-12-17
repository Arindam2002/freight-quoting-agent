"""Save a whole case run as a trace: JSON files, plus an HTML page that shows it.

The HTML is the viewer template with the JSON pasted inside, so it opens straight from
disk (a browser won't let a local page fetch a separate JSON file).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

VIEWER = Path(__file__).with_name("viewer.html")


def save_case_trace(path: Path, *, run, system: str, tools: list[dict], effort: str) -> Path:
    """Write <path>.json, <path>.responses.json (every raw API response) and <path>.html.
    One section per event, with the notebook before and after. Returns the HTML path."""
    events, raw = [], []
    for e in run.events:
        r = e.result
        events.append({
            "event": e.event, "user": e.user, "note": e.note, "changes": e.changes,
            "drafts": e.drafts, "notebook_before": e.notebook_before,
            "notebook_after": e.notebook_after, "stop": r.stop, "tool_calls": r.tool_calls,
            "cost": r.usage.cost(run.model),
            "calls": [{k: v for k, v in c.items() if k != "raw"} for c in r.records],
        })
        raw += [{"event": e.event["id"], "call": c["n"], "response": c["raw"]} for c in r.records]
    u = run.usage
    trace = {
        "meta": {"case_id": run.case_id, "model": run.model, "effort": effort, "context": run.context,
                 "saved_at": datetime.now(timezone.utc).isoformat()},
        "system": system,
        "tools": [{"name": t["name"], "description": t["description"]} for t in tools],
        "events": events,
        "score": None if run.score is None else {        # LogiBench runs: its judge scores later
            "total": run.score.total, "gate_passed": run.score.gate_passed,
            "parts": run.score.parts, "reasons": run.score.reasons},
        "result": {"tool_calls": sum(e.result.tool_calls for e in run.events),
                   "model_calls": u.pop("calls"), "cost": run.cost, "usage": u},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(trace, indent=1, default=str)
    path.with_suffix(".json").write_text(data)
    path.with_suffix(".responses.json").write_text(json.dumps(raw, indent=1, default=str))
    # "</" inside a <script> would end it early; "<\/" means the same thing to JSON.
    out = path.with_suffix(".html")
    out.write_text(VIEWER.read_text().replace("/*TRACE*/null", data.replace("</", "<\\/")))
    return out
