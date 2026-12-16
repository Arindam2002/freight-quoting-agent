"""The driver over a whole case, with a scripted fake Claude instead of the API."""

import re

import pytest
from anthropic.types.beta import BetaMessage

import quoting.agent.loop as loop
from quoting.agent.driver import run_case
from quoting.agent.prompts import WORK_EVENT
from quoting.agent.step import EVENT_TOOLS
from quoting.agent.trace import save_case_trace
from quoting.cases.generate import air_revision

USAGE = {"input_tokens": 10, "output_tokens": 5}


def message(stop: str, content: list[dict]) -> BetaMessage:
    return BetaMessage.model_validate({"id": "msg", "type": "message", "role": "assistant",
                                       "model": "fake", "stop_reason": stop, "stop_sequence": None,
                                       "content": content, "usage": USAGE})


class ScriptedClaude:
    """Per event: first call records the event in the notebook (and on the first event drafts a
    reply); second call ends with a note. Remembers every request it was sent."""

    requests: list[dict] = []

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
                    "draft_id": "ack", "event_id": event_id, "from_email": kw["_sender"],
                    "to": ["someone@example.com"], "subject": "Re: your request", "body": "On it.",
                    "evidence_ids": [event_id]}})
            return message("tool_use", uses)
        return message("end_turn", [{"type": "text", "text": f"Worked {event_id}."}])


@pytest.fixture
def case_run(monkeypatch):
    case = air_revision(7)
    sender = case["actor"]["available_senders"][0]
    ScriptedClaude.requests = []
    original = ScriptedClaude.create
    monkeypatch.setattr(ScriptedClaude, "create", lambda self, **kw: original(self, _sender=sender, **kw))
    monkeypatch.setattr(loop.anthropic, "Anthropic", ScriptedClaude)
    return case, run_case(case, model="claude-opus-5-5")


def test_every_event_is_worked_and_closed_by_code(case_run):
    case, run = case_run
    assert [e.event["id"] for e in run.events] == [e["id"] for e in case["events"]]
    assert all(e.note == f"Worked {e.event['id']}." for e in run.events)


def test_each_event_starts_a_fresh_conversation(case_run):
    _, run = case_run
    firsts = [r for r in ScriptedClaude.requests if r["n_messages"] == 1]
    assert len(firsts) == len(run.events)
    assert all(r["system"] == WORK_EVENT for r in ScriptedClaude.requests)


def test_the_notebook_carries_over_and_nothing_else(case_run):
    _, run = case_run
    opening = run.events[3].user
    assert "saw e-000" in opening and "saw e-002" in opening and "saw e-003" not in opening
    assert len(run.notebook.team_actions) == len(run.events)


def test_drafts_are_attributed_to_the_event_that_made_them(case_run):
    _, run = case_run
    assert [d["id"] for d in run.events[0].drafts] == ["ack"]
    assert all(not e.drafts for e in run.events[1:])


def test_the_run_is_scored_and_the_trace_saves(case_run, tmp_path):
    _, run = case_run
    assert run.score is not None and run.score.total == 0      # no quote, so the gate fails
    html = save_case_trace(tmp_path / "t", run=run, system=WORK_EVENT, tools=EVENT_TOOLS, effort="medium")
    assert html.exists() and (tmp_path / "t.responses.json").exists()
    assert "/*TRACE*/null" not in html.read_text()
