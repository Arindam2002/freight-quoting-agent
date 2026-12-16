"""Step 9: the long-conversation mode, and the experiment grid, with a scripted fake Claude."""

import json

import pytest

from conftest import ScriptedClaude, message
from quoting.agent.driver import run_case
from quoting.agent.prompts import WORK_EVENT, WORK_EVENT_CONVERSATION
from quoting.agent.step import _answer_dangling_tool_calls
from quoting.cases.generate import air_revision
from quoting.scripts.experiment import report, run_one


@pytest.fixture
def conversation_run(scripted_claude):
    case = air_revision(7)
    scripted_claude(case)
    return case, run_case(case, model="claude-opus-5-5", effort="medium", context="conversation")


def test_the_prompts_differ_only_in_the_memory_paragraph():
    assert "update_notebook" in WORK_EVENT and "update_notebook" not in WORK_EVENT_CONVERSATION
    tail = WORK_EVENT.split("If the email has attachments")[1]
    assert WORK_EVENT_CONVERSATION.endswith(tail)


def test_one_conversation_grows_across_emails(conversation_run):
    _, run = conversation_run
    sizes = [r["n_messages"] for r in ScriptedClaude.requests]
    assert sizes == sorted(sizes) and sizes[0] == 1
    assert len([s for s in sizes if s == 1]) == 1             # only the first email starts fresh
    assert all(r["system"] == WORK_EVENT_CONVERSATION for r in ScriptedClaude.requests)
    assert all("update_notebook" not in r["tools"] for r in ScriptedClaude.requests)


def test_who_we_are_is_said_once_and_there_is_no_notebook(conversation_run):
    _, run = conversation_run
    assert run.events[0].user.startswith("We are ")
    assert all(e.user.startswith("Now: ") for e in run.events[1:])
    assert not any("NOTEBOOK" in e.user for e in run.events)


def test_conversation_mode_still_drafts_closes_and_scores(conversation_run):
    case, run = conversation_run
    assert [e.event["id"] for e in run.events] == [e["id"] for e in case["events"]]
    assert [d["id"] for d in run.events[0].drafts] == ["ack"]
    assert run.context == "conversation" and run.score is not None


def test_unknown_context_mode_is_refused(scripted_claude):
    scripted_claude(air_revision(7))
    with pytest.raises(ValueError):
        run_case(air_revision(7), model="claude-opus-5-5", effort="medium", context="memory")


def test_tool_calls_left_by_a_stopped_email_are_answered():
    calls = message("max_tokens", [{"type": "tool_use", "id": "x1", "name": "read_mail",
                                    "input": {"email_id": "e-000"}}])
    history = [{"role": "user", "content": "first email"},
               {"role": "assistant", "content": calls.content}]
    _answer_dangling_tool_calls(history)
    assert history[-1]["role"] == "user"
    assert [b["tool_use_id"] for b in history[-1]["content"]] == ["x1"]
    _answer_dangling_tool_calls(history)                       # nothing left to answer
    assert len(history) == 3


def test_experiment_rows_and_report(scripted_claude, tmp_path):
    case = air_revision(8)
    scripted_claude(case)
    rows = [run_one(case, "claude-opus-5-5", context, "medium", tmp_path)
            for context in ("notebook", "conversation")]
    assert all("error" not in r and r["peak_context"] > 0 for r in rows)
    assert len(list((tmp_path / "traces").glob("*.html"))) == 2
    json.dumps(rows)                                           # results.jsonl lines
    table = report(rows + [{"case_id": "x", "model": "m", "context": "c", "error": "boom"}])
    assert "| opus-5-5 | conversation | 1 |" in table and "| opus-5-5 | notebook | 1 |" in table
    assert "x m c: boom" in table
