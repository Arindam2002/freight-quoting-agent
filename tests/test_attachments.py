"""Attachments: the PDF case variant, the time lock, read_attachment, MCP download, traces."""

import base64
import json

import pytest

from conftest import SEEDS
from quoting.agent.attachments import attachment_lines, handle_read_attachment
from quoting.agent.driver import run_case
from quoting.agent.loop import loggable
from quoting.cases.generate import air_revision
from quoting.world.fake import FakeWorld

DOC = "doc-000-1"


def released(case: dict) -> FakeWorld:
    world = FakeWorld(case)
    world.next_event()
    return world


@pytest.mark.parametrize("seed", SEEDS)
def test_shipment_details_are_only_in_the_pdf(seed):
    case = air_revision(seed, in_attachment=True)
    first, ship = case["events"][0], case["answer"]["shipment"]
    shown = first["subject"] + first["body"]
    assert not any(name in shown for name in ship["destination_names"])
    assert f"{ship['gross_weight_kg']:g} kg" not in shown
    pdf = base64.b64decode(first["attachments"][0]["data_b64"])
    assert pdf.startswith(b"%PDF") and pdf.rstrip().endswith(b"%%EOF")
    assert ship["destination_names"][0].encode() in pdf
    assert f"{ship['gross_weight_kg']:g} kg".encode() in pdf


def test_the_plain_case_has_no_attachments():
    assert not any(m.get("attachments") for m in air_revision(7)["events"])


def test_attachments_are_time_locked():
    world = FakeWorld(air_revision(7, in_attachment=True))
    assert "error" in world.list_documents("e-000")
    assert "error" in world.download_document(DOC)
    world.next_event()
    assert [d["id"] for d in world.list_documents("e-000")["items"]] == [DOC]
    assert world.download_document(DOC)["data"].startswith(b"%PDF")


def test_opening_message_line_lists_each_attachment():
    world = released(air_revision(7, in_attachment=True))
    assert attachment_lines(world, "e-000") == f"- {DOC}: packing_list.pdf (application/pdf, 1 KB)"
    assert attachment_lines(released(air_revision(7)), "e-000") == ""


def test_read_attachment_hands_claude_the_pdf():
    world = released(air_revision(7, in_attachment=True))
    blocks, is_error = handle_read_attachment(world, {"document_id": DOC})
    assert not is_error and blocks[1]["type"] == "document"
    assert blocks[1]["source"]["media_type"] == "application/pdf"
    assert base64.b64decode(blocks[1]["source"]["data"]) == world.download_document(DOC)["data"]


def test_read_attachment_errors_are_data():
    world = released(air_revision(7, in_attachment=True))
    output, is_error = handle_read_attachment(world, {"document_id": "doc-nope"})
    assert is_error and json.loads(output)["error"] == "Document unavailable"
    world.download_document = lambda _id: {"filename": "notes.txt", "data": b"hello"}
    output, is_error = handle_read_attachment(world, {"document_id": DOC})
    assert is_error and "Unsupported" in json.loads(output)["error"]


def test_download_through_mcp_matches_and_is_hash_checked(connect):
    case = air_revision(9, in_attachment=True)
    direct, remote = released(case), connect(case)
    remote.next_event()
    assert remote.list_documents("e-000") == direct.list_documents("e-000")
    assert remote.download_document(DOC) == direct.download_document(DOC)
    assert "error" in remote.download_document("doc-nope")


def test_traces_show_the_size_not_the_bytes():
    world = released(air_revision(7, in_attachment=True))
    blocks, _ = handle_read_attachment(world, {"document_id": DOC})
    logged = loggable(blocks)
    assert blocks[1]["source"]["data"] not in logged
    assert f"<{len(world.download_document(DOC)['data'])} bytes>" in logged


def test_the_driver_lists_attachments_in_the_opening_message(scripted_claude):
    case = air_revision(7, in_attachment=True)
    scripted_claude(case)
    run = run_case(case, model="claude-opus-5-5", effort="medium")
    assert f"ATTACHMENTS (open with read_attachment)\n- {DOC}" in run.events[0].user
    assert "ATTACHMENTS" not in run.events[1].user
