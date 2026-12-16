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
    """Stands in for anthropic.Anthropic. Per event: the first call records the event in the
    notebook (and on the first event drafts a reply from `sender`); the second ends with a note.
    Remembers every request it was sent."""

    requests: list[dict] = []
    sender = ""

    def __init__(self, **_):
        self.beta = self
        self.messages = self

    def create(self, **kw):
        msgs = kw["messages"]
        # Copy what matters now: the loop keeps appending to this same list after we return.
        ScriptedClaude.requests.append({"system": kw["system"], "n_messages": len(msgs)})
        event_id = re.search(r"Email being worked: (\S+)\.", msgs[0]["content"]).group(1)
        if len(msgs) == 1:
            uses = [{"type": "tool_use", "id": "t1", "name": "update_notebook",
                     "input": {"add_team_actions": [{"text": f"saw {event_id}", "source": event_id}]}}]
            if event_id == "e-000":
                uses.append({"type": "tool_use", "id": "t2", "name": "draft_email", "input": {
                    "draft_id": "ack", "event_id": event_id, "from_email": self.sender,
                    "to": ["someone@example.com"], "subject": "Re: your request", "body": "On it.",
                    "evidence_ids": [event_id]}})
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
