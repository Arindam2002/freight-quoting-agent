"""The whole case: release each email in turn, work it, carry only the notebook forward.

    run_events(world):                                    any mailbox: FakeWorld or McpWorld
        notebook = empty
        while next_event() is not done:
            notebook = work_event(world, notebook, event) # fresh context every time
    run_case(case) = run_events(FakeWorld(case)) + our checker's score
"""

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
    events: list[EventResult] = field(default_factory=list)
    notebook: Notebook = field(default_factory=Notebook)
    score: Score | None = None

    @property
    def cost(self) -> float:
        return sum(e.result.usage.cost(self.model) for e in self.events)


def run_events(world: MailboxClient, case_id: str, *, model: str = "claude-opus-5-5",
               effort: str = "medium", on_event: Callable[[EventResult], None] | None = None,
               on_tool=None) -> CaseRun:
    """Work every event the world releases. Knows nothing about answers or scores."""
    run = CaseRun(case_id, model)
    while not (released := world.next_event()).get("done"):
        if "error" in released:
            raise RuntimeError(released["error"])
        run.notebook, result = work_event(world, run.notebook, released, model=model,
                                          effort=effort, on_tool=on_tool)
        run.events.append(result)
        if on_event:
            on_event(result)
    return run


def run_case(case: dict, *, model: str = "claude-opus-5-5", effort: str = "medium",
             on_event: Callable[[EventResult], None] | None = None, on_tool=None) -> CaseRun:
    """A synthetic case: FakeWorld, then our checker."""
    world = FakeWorld(case)
    with tracer.start_as_current_span(f"case {case['case_id']}", attributes={
            Attr.OPENINFERENCE_SPAN_KIND: Kind.CHAIN.value, "case.model": model}) as span:
        run = run_events(world, case["case_id"], model=model, effort=effort,
                         on_event=on_event, on_tool=on_tool)
        # The answer key is read only here, after the agent is done.
        run.score = score(case, Run.from_world(world))
        span.set_attributes({"case.score": run.score.total, "case.cost_usd": round(run.cost, 4),
                             Attr.OUTPUT_VALUE: str(run.score)})
    return run
