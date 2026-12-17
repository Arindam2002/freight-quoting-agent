"""Prove each FakeWorld rule holds before any AI touches it.

Every test runs twice: on FakeWorld directly, and through MCP (McpWorld -> local MCP
server -> FakeWorld). Same answers both ways means McpWorld adds nothing and loses nothing.
"""

import json
from pathlib import Path

import pytest

from quoting.world.client import MailboxClient
from quoting.world.fake import FakeWorld

TINY = Path(__file__).parent / "fixtures" / "tiny.json"


@pytest.fixture(params=["direct", "mcp"])
def world(request):
    case = json.loads(TINY.read_text())
    if request.param == "direct":
        return FakeWorld(case)
    return request.getfixturevalue("connect")(case)


def draft_args(**overrides) -> dict:
    args = dict(draft_id="d1", event_id="e-001", from_email="pricing@demofwd.example",
                to=["rates@airlinkcargo.example"], cc=[], subject="Rate request PNQ-KWI",
                body="Please quote 80kg PNQ-KWI.", evidence_ids=["e-001"])
    return {**args, **overrides}


def test_fake_world_satisfies_the_protocol(world):
    client: MailboxClient = world  # a type checker verifies this line
    assert client.who_am_i()["business_clock"] == "2026-08-01T09:00:00+00:00"


# ---- rule 1: the time lock ----

def test_history_is_visible_before_any_event(world):
    assert "error" not in world.read_mail("h-001")


def test_future_mail_is_unavailable(world):
    world.next_event()                                   # only e-001 released
    assert world.read_mail("e-002") == {"error": "Message unavailable"}


def test_future_and_unknown_look_the_same(world):
    world.next_event()
    assert world.read_mail("e-002") == world.read_mail("no-such-id")


def test_mail_becomes_visible_once_released(world):
    world.next_event()
    world.complete_event("e-001", "asked suppliers")
    world.next_event()
    assert world.read_mail("e-002")["envelope"]["id"] == "e-002"


def test_search_does_not_find_future_mail(world):
    world.next_event()
    result = world.search_mail("PNQ-KWI")
    assert result["history"]["items"] == []              # e-002 is not out yet
    assert result["released_events"] == []


# ---- the event loop ----

def test_next_event_repeats_until_completed(world):
    first = world.next_event()
    again = world.next_event()
    assert first["event"]["id"] == again["event"]["id"] == "e-001"


def test_only_current_event_can_be_completed(world):
    world.next_event()
    assert "error" in world.complete_event("e-002", "skip")
    assert "error" in world.complete_event("e-001", "   ")   # a note is required


def test_replay_ends_with_done(world):
    for event_id in ("e-001", "e-002", "e-003"):
        world.next_event()
        world.complete_event(event_id, "handled")
    assert world.next_event() == {"done": True}


# ---- rule 2: literal search ----

def test_search_matches_subject_snippet_and_sender(world):
    assert world.search_mail("airlinkcargo")["history"]["items"][0]["id"] == "h-001"
    assert world.search_mail("KWI rates")["history"]["items"][0]["id"] == "h-002"


def test_search_ignores_the_body(world):
    # "USD 2.10" is only in h-001's body.
    assert world.search_mail("USD 2.10")["history"]["items"] == []


def test_search_is_literal_not_semantic(world):
    # Both words exist, but not together in this order.
    assert world.search_mail("Kuwait BOM")["history"]["items"] == []


def test_search_needs_three_characters(world):
    assert "error" in world.search_mail("KW")


# ---- rule 3: drafts ----

def test_draft_saved_for_current_event(world):
    world.next_event()
    assert world.draft_email(**draft_args())["status"] == "draft"
    assert len(world.list_drafts()["items"]) == 1


def test_draft_refused_for_stale_event(world):
    world.next_event()
    world.complete_event("e-001", "done")
    assert "error" in world.draft_email(**draft_args())     # e-001 is closed now


def test_draft_refused_before_any_event(world):
    assert "error" in world.draft_email(**draft_args())


def test_draft_refused_from_someone_elses_address(world):
    world.next_event()
    assert "error" in world.draft_email(**draft_args(from_email="me@gmail.com"))


def test_draft_refused_when_citing_future_mail(world):
    world.next_event()
    result = world.draft_email(**draft_args(evidence_ids=["e-002"]))
    assert result == {"error": "Message unavailable"}


def test_every_call_is_audited(world):
    world.next_event()
    world.read_mail("e-002")
    assert [a["tool"] for a in world.audit] == ["next_event", "read_mail"]


# ---- same shapes as the LogiBench server (checked against it with quoting.scripts.check_server) ----

def test_recipients_are_email_name_objects(world):
    item = world.search_mail("airlinkcargo")["history"]["items"][0]
    assert item["to_emails"] == [{"email": "pricing@demofwd.example", "name": ""}]
    assert world.read_mail("h-001")["envelope"]["to_emails"][0]["email"] == "pricing@demofwd.example"


def test_thread_lists_history_and_released_mail_separately(world):
    world.next_event()
    thread_id = world.read_mail("e-001")["envelope"]["thread_id"]
    result = world.read_thread(thread_id)
    assert set(result) == {"history", "released_events", "released_next_offset"}
    assert [e["id"] for e in result["released_events"]] == ["e-001"]
