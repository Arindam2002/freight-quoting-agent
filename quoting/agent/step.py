"""One event: build a fresh context, let the agent work, then close the event in code.

    notebook + new email ──> fresh messages ──> run_agent (read · draft · update_notebook)
                                                     │
                     notebook after, drafts made <───┘──> complete_event(note)   ← code, not model
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from quoting.agent.attachments import READ_ATTACHMENT, attachment_lines, handle_read_attachment
from quoting.agent.directory import SUPPLIER_DIRECTORY, handle_directory
from quoting.agent.loop import Result, run_agent
from quoting.agent.notebook import UPDATE_NOTEBOOK, Notebook, handle_update
from quoting.agent.prompts import WORK_EVENT
from quoting.agent.tools import DRAFT_EMAIL, READ_TOOLS
from quoting.world.client import MailboxClient

EVENT_TOOLS = READ_TOOLS + [READ_ATTACHMENT, SUPPLIER_DIRECTORY, DRAFT_EMAIL, UPDATE_NOTEBOOK]


@dataclass
class EventResult:
    event: dict                       # the event summary: id, date, from, subject, ...
    user: str                         # the opening message the agent saw
    notebook_before: dict
    notebook_after: dict
    changes: list[str]                # what update_notebook changed, in order
    drafts: list[dict]                # drafts created or replaced during this event
    note: str
    result: Result = field(repr=False)


def opening_message(me: dict, event: dict, mail: dict, nb: Notebook, attachments: str) -> str:
    actor = me["actor"]
    if attachments:
        attachments = f"\n\nATTACHMENTS (open with read_attachment)\n{attachments}"
    return (
        f"We are {actor['organization']} ({', '.join(actor['owned_mailbox_domains'])}). "
        f"Sending addresses: {', '.join(actor['available_senders'])}.\n"
        f"Now: {event['date']}. Email being worked: {event['id']}.\n\n"
        f"NOTEBOOK (your memory of earlier emails)\n{nb.render()}\n\n"
        f"NEW EMAIL\n{json.dumps(mail, indent=1, ensure_ascii=False)}{attachments}"
    )


def work_event(world: MailboxClient, nb: Notebook, released: dict, *,
               model: str, effort: str) -> tuple[Notebook, EventResult]:
    """Work one released event (the reply of next_event). Returns the new notebook."""
    event = released["event"]
    state = {"nb": nb, "changes": []}

    def update_notebook(args: dict) -> tuple[str, bool]:
        state["nb"], output, is_error = handle_update(state["nb"], args)
        if not is_error:
            state["changes"] += json.loads(output)["changed"]
        return output, is_error

    def supplier_directory(args: dict) -> tuple[str, bool]:
        result, is_error = handle_directory(world, args)
        return json.dumps(result, ensure_ascii=False), is_error

    drafts_before = {d["id"]: d for d in world.list_drafts()["items"]}
    user = opening_message(world.who_am_i(), event, released["current_mail"], nb,
                           attachment_lines(world, event["id"]))
    result = run_agent(world, WORK_EVENT, user, EVENT_TOOLS, model=model, effort=effort,
                       name=f"event {event['id']}",
                       handlers={"update_notebook": update_notebook,
                                 "supplier_directory": supplier_directory,
                                 "read_attachment": lambda a: handle_read_attachment(world, a)})

    drafts = [d for d in world.list_drafts()["items"] if drafts_before.get(d["id"]) != d]
    note = result.answer.strip() or "No note."
    if result.stop != "end_turn":                      # be honest about an unfinished event
        note = f"[stopped early: {result.stop}] {note}"
    closed = world.complete_event(event["id"], note)
    if "error" in closed:
        raise RuntimeError(f"could not close {event['id']}: {closed['error']}")

    return state["nb"], EventResult(event, user, nb.model_dump(), state["nb"].model_dump(),
                                    state["changes"], drafts, note, result)
