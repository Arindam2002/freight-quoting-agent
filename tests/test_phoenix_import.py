"""phoenix_import rebuilds the live span tree from a saved trace. No Phoenix server needed."""

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from quoting.scripts.phoenix_import import TOOL_SECONDS, import_trace

USAGE = {"input": 4, "cache_write": 100, "cache_read": 900, "output": 50}


def call(n, seconds, tools):
    blocks = [{"type": "thinking", "text": "plan"}] + [
        {"type": "tool_use", "id": f"t{n}{i}", "name": t, "input": {"q": i}} for i, t in enumerate(tools)]
    return {"n": n, "seconds": seconds, "model": "claude-opus-5-5", "stop_reason": "tool_use",
            "usage": USAGE, "blocks": blocks, "cost": 0.01,
            "tool_results": [{"id": f"t{n}{i}", "name": t, "input": {"q": i}, "output": "{}",
                              "is_error": False} for i, t in enumerate(tools)]}


def event(eid, calls):
    return {"event": {"id": eid}, "user": f"email {eid}", "note": "done", "stop": "end_turn",
            "tool_calls": sum(len(c["tool_results"]) for c in calls), "cost": 0.02, "calls": calls}


TRACE = {
    "meta": {"case_id": "air_revision-7", "model": "claude-opus-5-5", "effort": "medium",
             "context": "notebook", "saved_at": "2026-12-16T12:00:00+00:00"},
    "events": [event("e1", [call(1, 2.0, ["search_mail", "read_mail"]), call(2, 1.0, [])]),
               event("e2", [call(1, 3.0, ["draft_email"])])],
    "score": {"total": 100.0}, "result": {"cost": 0.04},
}


def spans():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    sent = import_trace(TRACE, provider.get_tracer("test"))
    return sent, {s.name: s for s in exporter.get_finished_spans()}, exporter.get_finished_spans()


def test_tree_has_one_span_per_case_email_call_and_tool():
    sent, _, all_spans = spans()
    assert sent == len(all_spans) == 1 + 2 + 3 + 3      # case, emails, model calls, tools
    kinds = [s.attributes["openinference.span.kind"] for s in all_spans]
    assert kinds.count("CHAIN") == 1 and kinds.count("AGENT") == 2
    assert kinds.count("LLM") == 3 and kinds.count("TOOL") == 3
    assert all(s.attributes["imported"] for s in all_spans)


def test_parents_match_a_live_run():
    _, by_name, all_spans = spans()
    case = by_name["case air_revision-7 · opus-5-5 · notebook"]
    e1, e2 = by_name["event e1"], by_name["event e2"]
    assert e1.parent.span_id == case.context.span_id == e2.parent.span_id
    assert by_name["draft_email"].parent.span_id == e2.context.span_id
    llms = [s for s in all_spans if s.name == "Messages"]
    assert {s.parent.span_id for s in llms} == {e1.context.span_id, e2.context.span_id}
    assert case.attributes["case.score"] == 100.0


def test_tokens_and_tool_calls_on_the_llm_span():
    _, _, all_spans = spans()
    first = next(s for s in all_spans if s.name == "Messages")
    a = first.attributes
    assert a["llm.token_count.prompt"] == 1004 and a["llm.token_count.completion"] == 50
    assert a["llm.token_count.prompt_details.cache_read"] == 900
    assert a["llm.output_messages.0.message.tool_calls.1.tool_call.function.name"] == "read_mail"


def test_times_are_laid_end_to_end_and_finish_at_saved_at():
    _, by_name, all_spans = spans()
    case = by_name["case air_revision-7 · opus-5-5 · notebook"]
    length = (case.end_time - case.start_time) / 1e9
    assert abs(length - (2.0 + 1.0 + 3.0 + 3 * TOOL_SECONDS)) < 1e-6
    assert abs(case.end_time - 1797422400 * 10**9) < 1000   # 2026-12-16T12:00:00Z, to 1 µs
    starts = [s.start_time for s in sorted(all_spans, key=lambda s: s.start_time)]
    assert starts == sorted(starts)
