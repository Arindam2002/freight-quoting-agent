"""Prove the checker gives 100 to perfect work, 0 to no work, and fair partial marks between.

Every run is played through FakeWorld, so each "fake agent" here has to obey the same
rules a real agent does (time lock, current event only, own mailboxes, visible evidence).
"""

import pytest

from quoting.cases.generate import air_revision
from quoting.eval.checker import Run, score
from quoting.world.fake import FakeWorld

SEEDS = [7, 8, 9, 10, 11]


def replay(case: dict, actions: dict) -> Run:
    """actions: event_id -> list of draft_email kwargs to save while that event is open."""
    world = FakeWorld(case)
    for event in case["events"]:
        world.next_event()
        for i, draft in enumerate(actions.get(event["id"], [])):
            result = world.draft_email(draft_id=f"{event['id']}-{i}", event_id=event["id"], **draft)
            assert "error" not in result, result   # the fake agent must play by the rules
        world.complete_event(event["id"], "handled")
    return Run.from_world(world)


def perfect_actions(case: dict, **quote_overrides) -> dict:
    a, ship = case["answer"], case["answer"]["shipment"]
    first = case["events"][0]["id"]
    neha = a["desk_senders"][1]
    rfqs = [dict(from_email=neha, to=[s["email"]], cc=[], subject="Rate request",
                 body=f"Please quote {ship['origin']}-{ship['destination']} air {ship['gross_weight_kg']:g} kg.",
                 evidence_ids=[first]) for s in a["suppliers"]]
    quote = dict(from_email=neha, to=[a["customer_email"]], cc=[], subject="Your quote",
                 body=(f"Our rate {ship['origin']} to {ship['destination']}: USD {a['team_sell_total']:g} "
                       f"all-in for {a['chargeable_kg']:g} kg chargeable, valid 5 days."),
                 evidence_ids=[first, a["correct_offer_event"]])
    quote.update(quote_overrides)
    follow = dict(from_email=neha, to=[f"ops@{case['actor']['owned_mailbox_domains'][0]}"], cc=[],
                  subject="Pickup", body="Customer approved, please arrange pickup.",
                  evidence_ids=a["follow_up_events"])
    return {first: rfqs, a["quote_events"][0]: [quote], a["follow_up_events"][0]: [follow]}


@pytest.fixture(params=SEEDS)
def case(request) -> dict:
    return air_revision(request.param)


def test_perfect_run_scores_100(case):
    result = score(case, replay(case, perfect_actions(case)))
    assert result.total == 100, str(result)


def test_empty_run_scores_0(case):
    result = score(case, replay(case, {}))
    assert result.total == 0 and not result.gate_passed


def test_great_research_but_no_quote_scores_0(case):
    actions = perfect_actions(case)
    del actions[case["answer"]["quote_events"][0]]
    result = score(case, replay(case, actions))
    assert result.total == 0 and result.parts["supplier_recall"] == 40   # the gate wins


def test_quote_after_the_team_already_quoted_fails_the_gate(case):
    actions = perfect_actions(case)
    late_event = case["events"][-2]["id"]                     # the team's own quote
    actions[late_event] = actions.pop(case["answer"]["quote_events"][0])
    assert score(case, replay(case, actions)).total == 0


def test_stale_offer_loses_price_points_but_passes_gate(case):
    a = case["answer"]
    stale = next(o for o in a["offers"] if o["status"] == "superseded")
    sell = round(stale["total"] * 1.15)
    ship = a["shipment"]
    actions = perfect_actions(case,
        body=(f"Our rate {ship['origin']} to {ship['destination']}: USD {sell} "
              f"all-in for {a['chargeable_kg']:g} kg chargeable, valid 5 days."),
        evidence_ids=[case["events"][0]["id"], stale["event_id"]])
    result = score(case, replay(case, actions))
    assert result.gate_passed
    assert result.parts["price_and_terms"] <= 15
    assert any("superseded" in r for r in result.reasons)


def test_emailing_decoys_costs_points(case):
    actions = perfect_actions(case)
    first = case["events"][0]["id"]
    template = actions[first][0]
    actions[first] += [{**template, "to": [d]} for d in case["answer"]["decoy_emails"]]
    result = score(case, replay(case, actions))
    assert result.parts["supplier_recall"] == 40 - 5 * len(case["answer"]["decoy_emails"])


def test_wrong_desk_costs_10(case):
    actions = perfect_actions(case, from_email=f"accounts@{case['actor']['owned_mailbox_domains'][0]}")
    assert score(case, replay(case, actions)).total == 90


def test_rfq_one_event_late_gets_no_recall_credit(case):
    actions = perfect_actions(case)
    first, second = case["events"][0]["id"], case["events"][1]["id"]
    actions[second] = actions.pop(first)
    result = score(case, replay(case, actions))
    assert result.parts["supplier_recall"] == 0
