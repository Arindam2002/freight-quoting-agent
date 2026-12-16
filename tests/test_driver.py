"""The driver over a whole case, with a scripted fake Claude instead of the API."""

import pytest

from conftest import ScriptedClaude
from quoting.agent.driver import run_case
from quoting.agent.prompts import WORK_EVENT
from quoting.agent.step import EVENT_TOOLS
from quoting.agent.trace import save_case_trace
from quoting.cases.generate import air_revision

@pytest.fixture
def case_run(scripted_claude):
    case = air_revision(7)
    scripted_claude(case)
    return case, run_case(case, model="claude-opus-5-5", effort="medium")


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
