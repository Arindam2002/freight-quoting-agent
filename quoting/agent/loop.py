"""The agent loop: a model in a loop, choosing tools; our code runs them.

    messages -> Claude -> stop_reason?
        tool_use   -> run each tool on the mailbox, send the results back, go round again
        end_turn   -> finished: return the answer
        max_tokens / refusal / step limit -> stop and say why
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from typing import Callable

import anthropic
from dotenv import load_dotenv

from openinference.semconv.trace import OpenInferenceSpanKindValues as Kind
from openinference.semconv.trace import SpanAttributes as Attr

from quoting.agent.telemetry import tracer
from quoting.agent.tools import run_tool
from quoting.world.client import MailboxClient

load_dotenv()

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"

# USD per million tokens.
PRICES = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_write": 5.00, "cache_read": 0.20},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
}


@dataclass
class Usage:
    calls: int = 0
    input: int = 0
    output: int = 0
    cache_write: int = 0
    cache_read: int = 0

    def add(self, u) -> None:
        self.calls += 1
        self.input += u.input_tokens
        self.output += u.output_tokens
        self.cache_write += u.cache_creation_input_tokens or 0
        self.cache_read += u.cache_read_input_tokens or 0

    def cost(self, model: str) -> float:
        p = PRICES[model]
        return (self.input * p["input"] + self.output * p["output"]
                + self.cache_write * p["cache_write"] + self.cache_read * p["cache_read"]) / 1e6


@dataclass
class Result:
    answer: str
    stop: str                      # end_turn, max_tokens, refusal, step_limit
    tool_calls: int
    usage: Usage
    records: list = field(repr=False, default_factory=list)  # one per model call, for traces


def _block(b) -> dict:
    """One content block from Claude's reply, as plain JSON for the trace."""
    if b.type == "thinking":
        return {"type": "thinking", "text": b.thinking}
    if b.type == "text":
        return {"type": "text", "text": b.text}
    if b.type == "tool_use":
        return {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
    return {"type": b.type}


def run_agent(world: MailboxClient, system: str, user: str, tools: list[dict], *,
              name: str, model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT,
              max_tool_calls: int = 15, handlers: dict[str, Callable] | None = None,
              history: list | None = None) -> Result:
    """Run the loop inside one AGENT span. Model calls and tool calls nest under it.

    history: an earlier conversation to continue (the long-conversation mode). `user` is
    appended to it and the list grows in place, so the caller keeps it for the next email.
    Without it, every call starts a fresh conversation.

    handlers: tools that are not mailbox tools, e.g. {"update_notebook": fn}. Each fn takes
    the tool's input and returns (output, is_error); output is JSON text, or content blocks
    (e.g. a PDF for read_attachment). Anything else goes to the mailbox.
    """
    with tracer.start_as_current_span(name, attributes={
            Attr.OPENINFERENCE_SPAN_KIND: Kind.AGENT.value,
            Attr.INPUT_VALUE: user,
            "agent.model": model, "agent.effort": effort}) as span:
        messages = [] if history is None else history
        messages.append({"role": "user", "content": user})
        result = _loop(world, system, messages, tools, model, effort, max_tool_calls, handlers or {})
        span.set_attributes({
            Attr.OUTPUT_VALUE: result.answer,
            "agent.stop": result.stop,
            "agent.tool_calls": result.tool_calls,
            "agent.model_calls": result.usage.calls,
            "agent.cost_usd": round(result.usage.cost(model), 4)})
        return result


def _loop(world, system, messages, tools, model, effort, max_tool_calls, handlers) -> Result:
    # open_telemetry=False: the SDK has its own spans; Phoenix's instrumentor makes ours.
    client = anthropic.Anthropic(open_telemetry=False)
    usage, tool_calls = Usage(), 0
    records: list = []

    while True:
        started = time.time()
        response = client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=system,
            tools=tools,
            messages=messages,
            tool_choice={"type": "auto"},          # Opus 5.5 rejects forced tool choice
            output_config={"effort": effort},
            thinking={"type": "adaptive", "display": "summarized"},
            cache_control={"type": "ephemeral"},   # cache the growing prefix between turns
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                   # if a safety classifier declines, retry elsewhere
        )
        usage.add(response.usage)
        u = response.usage
        record = {
            "n": usage.calls,
            "sent_messages": len(messages),
            "seconds": round(time.time() - started, 1),
            "model": response.model,
            "stop_reason": response.stop_reason,
            "usage": {"input": u.input_tokens, "cache_write": u.cache_creation_input_tokens or 0,
                      "cache_read": u.cache_read_input_tokens or 0, "output": u.output_tokens},
            "blocks": [_block(b) for b in response.content],
            "tool_results": [],
            # Untouched API response, for debugging.
            "raw": {"request_id": getattr(response, "_request_id", None), **response.model_dump(mode="json")},
        }
        record["cost"] = Usage(1, **record["usage"]).cost(model)
        records.append(record)

        # Keep Claude's whole turn, thinking blocks included, exactly as returned.
        messages.append({"role": "assistant", "content": response.content})
        text = "".join(b.text for b in response.content if b.type == "text")

        if response.stop_reason != "tool_use":          # end_turn, max_tokens, refusal, ...
            return Result(text, str(response.stop_reason), tool_calls, usage, records)

        # Every tool_use block must get a tool_result with the same id, errors included.
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            if tool_calls >= max_tool_calls:
                output, is_error = '{"error": "Tool budget used up. Answer with what you have."}', True
            else:
                tool_calls += 1
                output, is_error = traced_tool(world, block.name, block.input, handlers)
            record["tool_results"].append({"id": block.id, "name": block.name, "input": block.input,
                                           "output": loggable(output), "is_error": is_error})
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": output, "is_error": is_error})
        messages.append({"role": "user", "content": results})

        # Past the budget every tool call returns an error, so the model should answer on
        # its next turn. If it keeps asking anyway, stop: a backstop on model calls.
        max_model_calls = max_tool_calls + 3
        if usage.calls > max_model_calls:
            return Result(text, "step_limit", tool_calls, usage, records)


def loggable(output: str | list[dict]) -> str:
    """Tool output as text for traces: a file block shows its size, not its base64 bytes."""
    if isinstance(output, str):
        return output
    def short(b: dict) -> dict:
        size = len(base64.b64decode(b["source"]["data"]))
        return {**b, "source": {**b["source"], "data": f"<{size} bytes>"}}
    return json.dumps([short(b) if "source" in b else b for b in output])


def traced_tool(world: MailboxClient, name: str, args: dict,
                handlers: dict[str, Callable]) -> tuple[str | list[dict], bool]:
    """Run one tool inside a TOOL span: name, arguments, result, and whether it failed."""
    with tracer.start_as_current_span(name, attributes={
            Attr.OPENINFERENCE_SPAN_KIND: Kind.TOOL.value,
            Attr.TOOL_NAME: name,
            Attr.INPUT_VALUE: json.dumps(args)}) as span:
        if name in handlers:
            output, is_error = handlers[name](args)
        else:
            output, is_error = run_tool(world, name, args)
        span.set_attributes({Attr.OUTPUT_VALUE: loggable(output), "tool.is_error": is_error})
        return output, is_error
