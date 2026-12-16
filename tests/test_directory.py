"""The supplier directory, on generated cases. No API calls."""

import json

import pytest

from quoting.agent.directory import build_directory, handle_directory
from quoting.agent.step import EVENT_TOOLS
from quoting.cases.generate import GULF, air_revision
from quoting.world.fake import FakeWorld

OURS = {"kestrelcargo.example"}


@pytest.fixture(params=[7, 8, 9, 10, 11])
def world_and_case(request):
    case = air_revision(request.param)
    world = FakeWorld(case)
    world.next_event()                       # the customer's request is the open email
    return world, case


def lane_terms(case):
    dest = case["events"][0]["subject"]      # e.g. "Air freight quote Pune to Doha - ..."
    for code, names in GULF.items():
        if any(n in dest for n in names):
            return names + [code]
    raise AssertionError("destination not found")


def test_every_supplier_the_team_asked_is_listed(world_and_case):
    world, case = world_and_case
    found = {s["email"] for s in build_directory(world, lane_terms(case), OURS)["suppliers"]}
    team_asked = {e["to_emails"][0] for e in case["events"]
                  if e["from_email"].startswith("neha.patil") and e["subject"].startswith("Rate request")}
    assert team_asked and team_asked <= found


def test_our_staff_and_customers_are_never_suppliers(world_and_case):
    world, case = world_and_case
    result = build_directory(world, lane_terms(case), OURS)
    for s in result["suppliers"]:
        assert not s["email"].endswith("@kestrelcargo.example")
    customer = case["events"][0]["from_email"]
    assert customer not in {s["email"] for s in result["suppliers"]}


def test_closure_notice_shows_in_latest_mail():
    world = FakeWorld(air_revision(8))
    world.next_event()
    rows = {s["email"]: s for s in build_directory(world, ["DOH", "Doha"], OURS)["suppliers"]}
    orbit = rows["vikram.nair@orbitfreight.example"]
    assert any("closing our Middle East air desk" in m["first_line"] for m in orbit["latest_distinct_mail"])


def test_latest_mail_skips_repeated_snippets(world_and_case):
    world, case = world_and_case
    for s in build_directory(world, lane_terms(case), OURS)["suppliers"]:
        lines = [m["first_line"] for m in s["latest_distinct_mail"]]
        assert len(lines) == len(set(lines))


def test_suppliers_are_ranked_newest_lane_reply_first(world_and_case):
    world, case = world_and_case
    dates = [s["newest_lane_replies"][0]["date"]
             for s in build_directory(world, lane_terms(case), OURS)["suppliers"]]
    assert dates == sorted(dates, reverse=True)


def test_ocean_carrier_newsletter_is_not_a_supplier():
    world = FakeWorld(air_revision(7))
    world.next_event()
    result = build_directory(world, ["Dubai", "Kuwait", "Jebel Ali"], OURS)
    assert "rates@gulfoceanlines.example" not in {s["email"] for s in result["suppliers"]}
    assert "rates@gulfoceanlines.example" in {o["email"] for o in result["other_senders"]}


def test_tool_reports_bad_terms_as_an_error():
    world = FakeWorld(air_revision(7))
    world.next_event()
    result, is_error = handle_directory(world, {"terms": ["a", " "]})
    assert is_error and "3 or more" in result["error"]


def test_tool_is_offered_to_the_agent_with_a_clean_schema():
    tool = next(t for t in EVENT_TOOLS if t["name"] == "supplier_directory")
    assert tool["input_schema"]["required"] == ["terms"]
    json.dumps(tool)


def test_a_term_with_more_mail_than_the_cap_is_reported(monkeypatch):
    import quoting.agent.directory as directory
    monkeypatch.setattr(directory, "PAGES_PER_TERM", 1)          # 50 emails per term
    world = FakeWorld(air_revision(7))
    world.next_event()
    result = build_directory(world, ["kestrelcargo", "Dubai"], OURS)
    assert result["terms_with_more_mail_than_read"] == ["kestrelcargo"]


def test_only_the_top_rows_are_shown_and_the_rest_counted(monkeypatch):
    import quoting.agent.directory as directory
    world = FakeWorld(air_revision(8))
    world.next_event()
    everyone = build_directory(world, ["DOH", "Doha"], OURS)["suppliers"]
    monkeypatch.setattr(directory, "MAX_SUPPLIERS", 2)
    result = build_directory(world, ["DOH", "Doha"], OURS)
    assert [s["email"] for s in result["suppliers"]] == [s["email"] for s in everyone[:2]]
    assert result["more_suppliers_not_shown"] == len(everyone) - 2
