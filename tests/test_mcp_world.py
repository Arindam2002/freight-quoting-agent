"""McpWorld end to end over a local MCP server: auth, tools, the directory, a whole case."""

import pytest

import quoting.agent.loop as loop
from mcp_fake_server import TOKEN
from quoting.agent.directory import handle_directory
from quoting.agent.driver import run_case, run_events
from quoting.cases.generate import air_revision
from quoting.eval.checker import Run, score
from quoting.world.fake import FakeWorld
from quoting.world.mcp_world import McpWorld
from test_driver import ScriptedClaude

THEIR_TOOLS = ["complete_event", "draft_email", "list_drafts", "next_event", "read_mail",
               "read_thread", "search_mail", "who_am_i"]


def test_wrong_token_is_refused(mcp_server):
    holder, url = mcp_server
    holder.world = FakeWorld(air_revision(7))
    with pytest.raises(ConnectionError, match="401 Unauthorized"):
        McpWorld(url, headers={"Authorization": "Bearer wrong"})


def test_server_offers_the_tools_mcpworld_calls(connect):
    assert connect(air_revision(7)).tool_names() == THEIR_TOOLS


def test_supplier_directory_is_identical_through_mcp(connect):
    case = air_revision(8)
    direct, remote = FakeWorld(case), connect(case)
    direct.next_event(), remote.next_event()
    args = {"terms": ["DOH", "Doha", "Qatar"]}
    assert handle_directory(remote, args) == handle_directory(direct, args)


def test_unicode_survives_the_round_trip(connect):
    case = air_revision(7)
    world = connect(case)
    released = world.next_event()
    sender = case["actor"]["available_senders"][0]
    body = "Tarif: 2,10 €/kg — délai 3 jours ✈"
    world.draft_email("u", released["event"]["id"], sender, ["x@example.com"], [], "Ünïcode",
                      body, [])
    assert world.list_drafts()["items"][0]["body"] == body


def test_a_whole_case_runs_through_mcp_and_scores_the_same(connect, monkeypatch):
    case = air_revision(7)
    sender = case["actor"]["available_senders"][0]
    original = ScriptedClaude.create
    monkeypatch.setattr(ScriptedClaude, "create", lambda self, **kw: original(self, _sender=sender, **kw))
    monkeypatch.setattr(loop.anthropic, "Anthropic", ScriptedClaude)

    ScriptedClaude.requests = []
    expected = run_case(case, model="claude-opus-5-5")

    ScriptedClaude.requests = []
    world = connect(case)
    run = run_events(world, case["case_id"], model="claude-opus-5-5")

    assert [e.event["id"] for e in run.events] == [e.event["id"] for e in expected.events]
    assert [e.note for e in run.events] == [e.note for e in expected.events]
    assert score(case, Run.from_world(world)).total == expected.score.total
