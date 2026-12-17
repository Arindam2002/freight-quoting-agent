"""The whole case: release each email in turn and work it.

context="notebook" (ours): fresh context every email; only the notebook carries over.
context="conversation" (step 9's baseline): one conversation that keeps everything."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from openinference.semconv.trace import OpenInferenceSpanKindValues as Kind
from openinference.semconv.trace import SpanAttributes as Attr

from quoting.agent.notebook import Notebook
from quoting.agent.step import EventResult, work_event
from quoting.agent.telemetry import tracer
from quoting.eval.checker import Run, Score, score
from quoting.world.client import MailboxClient
from quoting.world.fake import FakeWorld


@dataclass
class CaseRun:
    case_id: str
    model: str
    context: str = "notebook"
    events: list[EventResult] = field(default_factory=list)
    notebook: Notebook = field(default_factory=Notebook)
    score: Score | None = None

    @property
    def cost(self) -> float:
        return sum(e.result.usage.cost(self.model) for e in self.events)

    @property
    def usage(self) -> dict[str, int]:
        return {k: sum(getattr(e.result.usage, k) for e in self.events)
                for k in ("input", "cache_write", "cache_read", "output", "calls")}


def run_events(world: MailboxClient, case_id: str, *, model: str, effort: str,
               context: str = "notebook",
               on_event: Callable[[EventResult], None] | None = None) -> CaseRun:
    """Work every event the world releases. Knows nothing about answers or scores."""
    if context not in ("notebook", "conversation"):
        raise ValueError(f"unknown context mode {context!r}")
    run = CaseRun(case_id, model, context)
    history = [] if context == "conversation" else None
    while not (released := world.next_event()).get("done"):
        if "error" in released:
            raise RuntimeError(released["error"])
        run.notebook, result = work_event(world, run.notebook, released, model=model,
                                          effort=effort, history=history)
        run.events.append(result)
        if on_event:
            on_event(result)
    return run


def run_case(case: dict, *, model: str, effort: str, context: str = "notebook",
             on_event: Callable[[EventResult], None] | None = None) -> CaseRun:
    """A generated case: FakeWorld, then the local checker."""
    world = FakeWorld(case)
    with tracer.start_as_current_span(f"case {case['case_id']}", attributes={
            Attr.OPENINFERENCE_SPAN_KIND: Kind.CHAIN.value, "case.model": model,
            "case.context": context}) as span:
        run = run_events(world, case["case_id"], model=model, effort=effort,
                         context=context, on_event=on_event)
        # The answer key is read only here, after the agent is done.
        run.score = score(case, Run.from_world(world))
        span.set_attributes({"case.score": run.score.total, "case.cost_usd": round(run.cost, 4),
                             Attr.OUTPUT_VALUE: str(run.score)})
    return run


def show_event(model: str) -> Callable[[EventResult], None]:
    """An on_event callback that prints what the agent did for each email."""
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
