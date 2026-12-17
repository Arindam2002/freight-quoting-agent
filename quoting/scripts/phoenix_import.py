"""Load saved run traces into Phoenix after the run. Free: no model calls.

Runs inside Harbor's container can't reach Phoenix, but every run saves a trace (case.json)
holding each email, model call and tool call. This rebuilds the spans a live `--phoenix` run
sends, with the same names and attributes, and sends them to Phoenix on localhost:6006.

    uv run phoenix serve                                    # in another terminal
    uv run python -m quoting.scripts.phoenix_import runs/harbor/*/*/agent/case.json --project logibench

Timing: the trace stores each model call's duration but not its start time, and no tool
durations. Calls are laid end to end so the run finishes at the trace's saved_at time, and
each tool call gets TOOL_SECONDS. Tokens, costs and content are exact; the gaps are not. Every
span carries `imported=true` so nobody mistakes the times for measured ones.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from openinference.semconv.trace import MessageAttributes as Msg
from openinference.semconv.trace import OpenInferenceSpanKindValues as Kind
from openinference.semconv.trace import SpanAttributes as Attr
from openinference.semconv.trace import ToolCallAttributes as ToolCall
from opentelemetry.trace import set_span_in_context

TOOL_SECONDS = 0.05


def import_trace(trace: dict, tracer, *, label: str = "", score: float | None = None) -> int:
    """Send one saved trace to `tracer` as spans. Returns the number of spans sent.
    score: for LogiBench runs, the judge's score (the trace itself has none)."""
    meta, model = trace["meta"], trace["meta"]["model"]
    calls = [c for e in trace["events"] for c in e["calls"]]
    total = sum(c["seconds"] + TOOL_SECONDS * len(c["tool_results"]) for c in calls)
    end = datetime.fromisoformat(meta["saved_at"]).timestamp()
    clock = Clock(end - total)
    if score is None and trace["score"]:
        score = trace["score"]["total"]

    context = meta.get("context", "notebook")    # traces from before step 9 have no context
    name = f"case {meta['case_id']} · {model.removeprefix('claude-')} · {context}"
    name += f" · {label}" if label else ""
    case = tracer.start_span(name, start_time=clock.ns(), attributes=clean({
        Attr.OPENINFERENCE_SPAN_KIND: Kind.CHAIN.value, "imported": True,
        "case.model": model, "case.context": context,
        "case.score": score, "case.cost_usd": round(trace["result"]["cost"], 4)}))
    sent = 1
    for e in trace["events"]:
        sent += _event(e, tracer, case, clock, model, meta["effort"])
    case.end(end_time=clock.ns())
    return sent


def _event(e: dict, tracer, parent, clock: Clock, model: str, effort: str) -> int:
    """One email: an AGENT span with an LLM span per model call and a TOOL span per tool call."""
    span = tracer.start_span(f"event {e['event']['id']}", context=set_span_in_context(parent),
                             start_time=clock.ns(), attributes={
        Attr.OPENINFERENCE_SPAN_KIND: Kind.AGENT.value, "imported": True,
        Attr.INPUT_VALUE: e["user"], Attr.OUTPUT_VALUE: e["note"],
        "agent.model": model, "agent.effort": effort, "agent.stop": e["stop"],
        "agent.tool_calls": e["tool_calls"], "agent.model_calls": len(e["calls"]),
        "agent.cost_usd": round(e["cost"], 4)})
    inside = set_span_in_context(span)
    sent = 1
    for c in e["calls"]:
        llm = tracer.start_span("Messages", context=inside, start_time=clock.ns(),
                                attributes=_llm_attributes(c))
        llm.end(end_time=clock.advance(c["seconds"]))
        for t in c["tool_results"]:
            tool = tracer.start_span(t["name"], context=inside, start_time=clock.ns(), attributes={
                Attr.OPENINFERENCE_SPAN_KIND: Kind.TOOL.value, "imported": True,
                Attr.TOOL_NAME: t["name"], Attr.INPUT_VALUE: json.dumps(t["input"]),
                Attr.OUTPUT_VALUE: t["output"], "tool.is_error": t["is_error"]})
            tool.end(end_time=clock.advance(TOOL_SECONDS))
        sent += 1 + len(c["tool_results"])
    span.end(end_time=clock.ns())
    return sent


def _llm_attributes(c: dict) -> dict:
    """OpenInference names for one model call: tokens, cost, and the reply's blocks."""
    u = c["usage"]
    out = f"{Attr.LLM_OUTPUT_MESSAGES}.0."
    attrs = {
        Attr.OPENINFERENCE_SPAN_KIND: Kind.LLM.value, "imported": True,
        Attr.LLM_PROVIDER: "anthropic", Attr.LLM_MODEL_NAME: c["model"],
        Attr.LLM_TOKEN_COUNT_PROMPT: u["input"] + u["cache_read"] + u["cache_write"],
        Attr.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_READ: u["cache_read"],
        Attr.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_WRITE: u["cache_write"],
        Attr.LLM_TOKEN_COUNT_COMPLETION: u["output"],
        Attr.LLM_TOKEN_COUNT_TOTAL: u["input"] + u["cache_read"] + u["cache_write"] + u["output"],
        Attr.LLM_COST_TOTAL: c["cost"],
        Attr.OUTPUT_VALUE: json.dumps(c["blocks"]), Attr.OUTPUT_MIME_TYPE: "application/json",
        "llm.stop_reason": c["stop_reason"],
        out + Msg.MESSAGE_ROLE: "assistant",
        out + Msg.MESSAGE_CONTENT: "\n\n".join(
            b["text"] for b in c["blocks"] if b["type"] in ("thinking", "text") and b.get("text")),
    }
    tool_uses = [b for b in c["blocks"] if b["type"] == "tool_use"]
    for i, b in enumerate(tool_uses):
        call = f"{out}{Msg.MESSAGE_TOOL_CALLS}.{i}."
        attrs[call + ToolCall.TOOL_CALL_FUNCTION_NAME] = b["name"]
        attrs[call + ToolCall.TOOL_CALL_FUNCTION_ARGUMENTS_JSON] = json.dumps(b["input"])
    return attrs


class Clock:
    """Fake wall clock for the rebuilt spans, in seconds since the epoch."""

    def __init__(self, start: float):
        self.now = start

    def ns(self) -> int:
        return int(self.now * 1e9)

    def advance(self, seconds: float) -> int:
        self.now += seconds
        return self.ns()


def clean(attrs: dict) -> dict:
    """OpenTelemetry rejects None values; drop them."""
    return {k: v for k, v in attrs.items() if v is not None}


def judge_score(trace_path: Path) -> float | None:
    """A Harbor trial keeps the LogiBench judge's score next to the agent's folder. SCORE.json
    holds each rubric version's [low, high] total; "v6" is the one Harbor reports as reward."""
    f = trace_path.parent.parent / "verifier" / "SCORE.json"
    return json.loads(f.read_text())["v6"][0] if f.exists() else None


def label_for(trace_path: Path) -> str:
    """Name a run by its folder: the Harbor job (its traces are all called case.json), or
    the experiment (step9, step9-weight) for traces under <experiment>/traces/."""
    return trace_path.parents[2].name if trace_path.stem == "case" else trace_path.parents[1].name


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("traces", nargs="+", type=Path, help="case.json files (not .responses.json)")
    ap.add_argument("--project", required=True, help="Phoenix project to load them into")
    args = ap.parse_args()

    from phoenix.otel import register  # Phoenix is a dev dependency only

    provider = register(project_name=args.project, batch=True, verbose=False,
                        set_global_tracer_provider=False)
    tracer = provider.get_tracer("freight-agents.import")
    for path in args.traces:
        if path.name.endswith(".responses.json"):
            continue
        n = import_trace(json.loads(path.read_text()), tracer, label=label_for(path),
                         score=judge_score(path))
        print(f"{n:4} spans  {path}")
    provider.force_flush()
    print(f"Open http://localhost:6006 and pick the '{args.project}' project.")


if __name__ == "__main__":
    main()
