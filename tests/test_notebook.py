"""The notebook's edit rules. No API calls: we play the agent by hand."""

import json

from quoting.agent.notebook import UPDATE_NOTEBOOK, Notebook, NotebookEdit, handle_update

FALCON, SKYLINE = "rates@falconair.example", "quotes@skyline.example"


def edit(nb: Notebook, args: dict) -> tuple[Notebook, dict, bool]:
    nb, out, is_error = handle_update(nb, args)
    return nb, json.loads(out), is_error


def offer(email: str, rate: float, source: str, **kw) -> dict:
    return {"supplier_email": email, "rate_per_kg": rate, "source": source, **kw}


def test_empty_notebook_says_so():
    assert "empty" in Notebook().render()


def test_shipment_fields_merge_across_edits():
    nb, _, _ = edit(Notebook(), {"shipment": {"origin": "PNQ", "gross_kg": 95, "source": "e-000"}})
    nb, out, err = edit(nb, {"shipment": {"chargeable_kg": 112, "source": "e-002"}})
    assert not err and out["changed"] == ["shipment: chargeable_kg"]
    s = nb.shipment
    assert (s.origin, s.gross_kg, s.chargeable_kg, s.sources) == ("PNQ", 95, 112, ["e-000", "e-002"])


def test_offers_get_ids_and_a_revision_supersedes_the_old_one():
    nb, _, _ = edit(Notebook(), {"add_offers": [offer(FALCON, 2.30, "e-004"), offer(SKYLINE, 2.52, "e-005")]})
    assert [o.id for o in nb.offers] == ["o1", "o2"]
    nb, out, err = edit(nb, {"add_offers": [offer(FALCON, 2.61, "e-006", supersedes="o1")]})
    assert not err and "o1 superseded by o3" in out["changed"]
    assert [o.status for o in nb.offers] == ["superseded", "current", "current"]


def test_quote_from_a_superseded_offer_is_refused_and_nothing_changes():
    nb, _, _ = edit(Notebook(), {"add_offers": [offer(FALCON, 2.30, "e-004")]})
    nb, _, _ = edit(nb, {"add_offers": [offer(FALCON, 2.61, "e-006", supersedes="o1")]})
    before = nb.model_dump()
    quote = {"draft_id": "q1", "offer_id": "o1", "buy": 257.6, "sell": 300, "event_id": "e-006"}
    nb, out, err = edit(nb, {"add_team_actions": [{"text": "x", "source": "e-006"}], "quote": quote})
    assert err and "superseded" in out["error"]
    assert nb.model_dump() == before            # all or nothing: the team action was not kept


def test_sell_below_buy_is_refused():
    nb, _, _ = edit(Notebook(), {"add_offers": [offer(FALCON, 2.30, "e-004")]})
    _, out, err = edit(nb, {"quote": {"draft_id": "q1", "offer_id": "o1", "buy": 300, "sell": 250,
                                      "event_id": "e-004"}})
    assert err and "below buy" in out["error"]


def test_unknown_offer_id_names_the_known_ones():
    nb, _, _ = edit(Notebook(), {"add_offers": [offer(FALCON, 2.30, "e-004")]})
    _, out, err = edit(nb, {"mark_offers": [{"id": "o9", "status": "superseded"}]})
    assert err and "o9" in out["error"] and "o1" in out["error"]


def test_wrong_types_and_unknown_fields_come_back_as_readable_problems():
    _, out, err = edit(Notebook(), {"add_offers": [offer(FALCON, "two dollars", "e-004")], "mood": "good"})
    assert err and out["error"].startswith("invalid edit")
    text = " ".join(out["problems"])
    assert "add_offers.0.rate_per_kg" in text and "mood" in text


def test_missing_source_is_refused():
    falcon = {"company": "Falcon", "email": FALCON, "why": "quoted KWI"}
    _, out, err = edit(Notebook(), {"add_suppliers": [falcon]})
    assert err and "source" in " ".join(out["problems"])


def test_same_supplier_email_updates_instead_of_duplicating():
    s = {"company": "Falcon", "email": FALCON, "why": "quoted KWI", "source": "h-010"}
    nb, _, _ = edit(Notebook(), {"add_suppliers": [s]})
    nb, out, _ = edit(nb, {"add_suppliers": [{**s, "email": FALCON.upper(), "why": "quoted KWI twice"}]})
    assert len(nb.suppliers) == 1 and nb.suppliers[0].why == "quoted KWI twice"
    assert out["changed"] == [f"supplier updated: {FALCON.upper()}"]


def test_drop_unknown_supplier_is_an_error():
    _, out, err = edit(Notebook(), {"drop_suppliers": ["nobody@x.example"]})
    assert err and "no supplier" in out["error"]


def test_render_shows_ids_status_and_sources():
    nb, _, _ = edit(Notebook(), {
        "shipment": {"origin": "PNQ", "destination": "KWI", "mode": "air", "source": "e-000"},
        "add_offers": [offer(FALCON, 2.30, "e-004", min_kg=45)],
    })
    nb, _, _ = edit(nb, {"add_offers": [offer(FALCON, 2.61, "e-006", supersedes="o1")]})
    text = nb.render()
    assert "SHIPMENT origin=PNQ destination=KWI mode=air [from e-000]" in text
    assert "OFFER o1 SUPERSEDED rates@falconair.example USD 2.3/kg, min 45 kg [e-004]" in text
    assert "OFFER o2 CURRENT" in text


def test_snapshot_round_trips():
    nb, _, _ = edit(Notebook(), {"add_offers": [offer(FALCON, 2.30, "e-004")], "open_questions": ["dims?"]})
    assert Notebook.model_validate(json.loads(nb.model_dump_json())) == nb


def test_tool_schema_is_one_plain_tree_matching_the_edit_model():
    schema = json.dumps(UPDATE_NOTEBOOK["input_schema"])
    assert "$ref" not in schema and "$defs" not in schema
    assert set(UPDATE_NOTEBOOK["input_schema"]["properties"]) == set(NotebookEdit.model_fields)
