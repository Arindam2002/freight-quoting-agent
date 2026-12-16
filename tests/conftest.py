"""Shared fixtures: generated cases, a scripted fake Claude, and one local MCP server."""

import re

import pytest
from anthropic.types.beta import BetaMessage

import quoting.agent.loop as loop
from mcp_fake_server import TOKEN, Holder, serve
from quoting.cases.generate import air_revision
from quoting.world.fake import FakeWorld
from quoting.world.mcp_world import McpWorld

SEEDS = [7, 8, 9, 10, 11]


@pytest.fixture(params=SEEDS)
def case(request) -> dict:
    return air_revision(request.param)


def message(stop: str, content: list[dict]) -> BetaMessage:
    return BetaMessage.model_validate({"id": "msg", "type": "message", "role": "assistant",
                                       "model": "fake", "stop_reason": stop, "stop_sequence": None,
                                       "content": content,
                                       "usage": {"input_tokens": 10, "output_tokens": 5}})


class ScriptedClaude:
    """Stands in for anthropic.Anthropic. On each new email it records the email in the notebook
    (if that tool is offered) and, on the first email, drafts a reply from `sender`; then it ends
    with a note. Works for both context modes. Remembers every request it was sent."""

    requests: list[dict] = []
    sender = ""

    def __init__(self, **_):
        self.beta = self
        self.messages = self

    def create(self, **kw):
        msgs = kw["messages"]
        tools = {t["name"] for t in kw["tools"]}
        # Copy what matters now: the loop keeps appending to this same list after we return.
        ScriptedClaude.requests.append({"system": kw["system"], "n_messages": len(msgs),
                                        "tools": tools})
        opening = next(m["content"] for m in reversed(msgs) if isinstance(m["content"], str))
        event_id = re.search(r"Email being worked: (\S+)\.", opening).group(1)
        uses = []
        if isinstance(msgs[-1]["content"], str):              # a new email has just arrived
            if "update_notebook" in tools:
                uses.append({"type": "tool_use", "id": f"n-{event_id}", "name": "update_notebook",
                             "input": {"add_team_actions": [{"text": f"saw {event_id}",
                                                             "source": event_id}]}})
            if event_id == "e-000":
                uses.append({"type": "tool_use", "id": "d-e-000", "name": "draft_email", "input": {
                    "draft_id": "ack", "event_id": event_id, "from_email": self.sender,
                    "to": ["someone@example.com"], "subject": "Re: your request", "body": "On it.",
                    "evidence_ids": [event_id]}})
        if uses:
            return message("tool_use", uses)
        return message("end_turn", [{"type": "text", "text": f"Worked {event_id}."}])


@pytest.fixture
def scripted_claude(monkeypatch):
    """scripted_claude(case) -> ScriptedClaude, patched in for the API and reset for this case."""
    monkeypatch.setattr(loop.anthropic, "Anthropic", ScriptedClaude)

    def _use(case: dict) -> type[ScriptedClaude]:
        monkeypatch.setattr(ScriptedClaude, "sender", case["actor"]["available_senders"][0])
        ScriptedClaude.requests = []
        return ScriptedClaude
    return _use


@pytest.fixture(scope="session")
def mcp_server():
    holder = Holder()
    with serve(holder) as url:
        yield holder, url


@pytest.fixture
def connect(mcp_server):
    """connect(case) -> an McpWorld talking over HTTP to a fresh FakeWorld for that case."""
    holder, url = mcp_server
    opened = []

    def _connect(case: dict) -> McpWorld:
        holder.world = FakeWorld(case)
        world = McpWorld(url, headers={"Authorization": f"Bearer {TOKEN}"})
        opened.append(world)
        return world

    yield _connect
    for world in opened:
        world.close()
