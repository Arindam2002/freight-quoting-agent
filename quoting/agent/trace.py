"""Save one agent run as a trace: a JSON file, plus an HTML page that shows it.

The HTML is the viewer template with the JSON pasted inside, so it opens straight from
disk (a browser won't let a local page fetch a separate JSON file).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from quoting.agent.loop import Result

VIEWER = Path(__file__).with_name("viewer.html")


def save_trace(path: Path, *, meta: dict, system: str, tools: list[dict], user: str,
               result: Result, model: str) -> Path:
    """Write <path>.json, <path>.html and <path>.responses.json; return the HTML path.

    responses.json holds the full API response of every model call, exactly as returned.
    """
    trace = {
        "meta": {**meta, "model": model, "saved_at": datetime.now(timezone.utc).isoformat()},
        "system": system,
        "tools": [{"name": t["name"], "description": t["description"]} for t in tools],
        "user": user,
        "calls": [{k: v for k, v in c.items() if k != "raw"} for c in result.calls],
        "result": {"answer": result.answer, "stop": result.stop, "tool_calls": result.tool_calls,
                   "model_calls": result.usage.calls, "cost": result.usage.cost(model),
                   "usage": {"input": result.usage.input, "cache_write": result.usage.cache_write,
                             "cache_read": result.usage.cache_read, "output": result.usage.output}},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(trace, indent=1, default=str)
    path.with_suffix(".json").write_text(data)
    raw = [{"call": c["n"], "response": c.get("raw")} for c in result.calls]
    path.with_suffix(".responses.json").write_text(json.dumps(raw, indent=1, default=str))
    # "</" inside a <script> would end it early; "<\/" means the same thing to JSON.
    html = VIEWER.read_text().replace("/*TRACE*/null", data.replace("</", "<\\/"))
    out = path.with_suffix(".html")
    out.write_text(html)
    return out


def save_case_trace(path: Path, *, run, system: str, tools: list[dict], effort: str) -> Path:
    """A whole case: one section per event, with the notebook before and after."""
    events, raw = [], []
    for e in run.events:
        r = e.result
        events.append({
            "event": e.event, "user": e.user, "note": e.note, "changes": e.changes,
            "drafts": e.drafts, "notebook_before": e.notebook_before,
            "notebook_after": e.notebook_after, "stop": r.stop, "tool_calls": r.tool_calls,
            "cost": r.usage.cost(run.model),
            "calls": [{k: v for k, v in c.items() if k != "raw"} for c in r.calls],
        })
        raw += [{"event": e.event["id"], "call": c["n"], "response": c.get("raw")} for c in r.calls]
    u = {k: sum(getattr(e.result.usage, k) for e in run.events)
         for k in ("input", "cache_write", "cache_read", "output", "calls")}
    trace = {
        "meta": {"case_id": run.case_id, "title": "Step 4: whole case, fresh context + notebook",
                 "model": run.model, "effort": effort,
                 "saved_at": datetime.now(timezone.utc).isoformat()},
        "system": system,
        "tools": [{"name": t["name"], "description": t["description"]} for t in tools],
        "events": events,
        "score": {"total": run.score.total, "gate_passed": run.score.gate_passed,
                  "parts": run.score.parts, "reasons": run.score.reasons},
        "result": {"answer": run.events[-1].note if run.events else "", "stop": "done",
                   "tool_calls": sum(e.result.tool_calls for e in run.events),
                   "model_calls": u.pop("calls"), "cost": run.cost, "usage": u},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(trace, indent=1, default=str)
    path.with_suffix(".json").write_text(data)
    path.with_suffix(".responses.json").write_text(json.dumps(raw, indent=1, default=str))
    out = path.with_suffix(".html")
    out.write_text(VIEWER.read_text().replace("/*TRACE*/null", data.replace("</", "<\\/")))
    return out
