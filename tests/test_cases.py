"""Checks on generated cases: they are reproducible, valid, solvable, and the answer never leaks."""

import json

import pytest

from quoting.cases.generate import GULF, air_revision
from quoting.world.fake import FakeWorld

SEEDS = [7, 8, 9, 10, 11]


@pytest.fixture(params=SEEDS)
def case(request) -> dict:
    return air_revision(request.param)


def test_same_seed_same_case():
    assert air_revision(7) == air_revision(7)
    assert air_revision(7) != air_revision(8)


def test_fake_world_accepts_it(case):
    FakeWorld(case)   # raises if dates or IDs are wrong


def test_history_is_realistically_noisy(case):
    assert 150 <= len(case["history"]) <= 300
    answer_suppliers = {s["email"] for s in case["answer"]["suppliers"]}
    from_suppliers = [m for m in case["history"] if m["from_email"] in answer_suppliers]
    assert len(from_suppliers) / len(case["history"]) < 0.10   # the signal is a small fraction


# ---- the answer is consistent with the emails ----

def test_exactly_one_superseded_offer_and_the_best_current_one_is_chosen(case):
    a = case["answer"]
    current = [o for o in a["offers"] if o["status"] == "current"]
    assert sum(o["status"] == "superseded" for o in a["offers"]) == 1
    best = min(current, key=lambda o: o["total"])
    assert a["correct_offer_event"] == best["event_id"]
    assert a["buy_total"] == best["total"]
    assert a["buy_total"] < a["team_sell_total"]


def test_every_offer_price_is_in_its_email(case):
    bodies = {e["id"]: e["body"] for e in case["events"]}
    for o in case["answer"]["offers"]:
        if o["status"] != "never_received":
            assert f"USD {o['rate_per_kg']}/kg" in bodies[o["event_id"]]


def test_chargeable_weight_is_at_least_gross(case):
    a = case["answer"]
    assert a["chargeable_kg"] >= a["shipment"]["gross_weight_kg"]


# ---- the case is solvable from what the agent can see ----

def test_each_supplier_can_be_found_with_short_searches_at_event_0(case):
    """At event 0 only history is visible. Searching the destination (code or city name)
    must surface every supplier the team asked, or the 40 recall points are impossible."""
    world = FakeWorld(case)
    world.next_event()
    found = set()
    for term in GULF[case["answer"]["shipment"]["destination"]]:      # e.g. "Kuwait", "KWI"
        found |= {m["from_email"] for m in world.search_mail(term, limit=50)["history"]["items"]}
    for s in case["answer"]["suppliers"]:
        assert s["email"] in found, s


# ---- the answer never leaks ----

def test_answer_is_not_reachable_through_any_tool(case):
    """Replay the whole case, call every read tool on everything visible, and make sure
    the secret token from the answer block never shows up."""
    world = FakeWorld(case)
    secret = case["answer"]["case_secret"]
    outputs = [world.who_am_i()]
    for event in case["events"]:
        outputs.append(world.next_event())
        for query in ("rate", "RE:", "USD", "answer", "secret", event["subject"][:20]):
            outputs.append(world.search_mail(query, limit=50))
        for mail in case["history"] + case["events"]:
            outputs.append(world.read_mail(mail["id"]))
            outputs.append(world.read_thread(mail["thread_id"]))
        outputs.append(world.complete_event(event["id"], "checked"))
    outputs.append(world.list_drafts())

    assert secret not in json.dumps(outputs)
    assert secret not in json.dumps(vars(world), default=str)   # not even stored inside


def test_secret_is_not_in_the_mail_itself(case):
    secret = case["answer"]["case_secret"]
    assert secret not in json.dumps(case["history"] + case["events"])
