"""One event: build the context, let the agent work, then close the event in code.

    notebook + new email ──> fresh messages ──> run_agent (read · draft · update_notebook)
                                                     │
                     notebook after, drafts made <───┘──> complete_event(note)   ← code, not model

Step 9 compares this with the obvious alternative, context="conversation": no notebook, each
new email is appended to one conversation that holds everything since the first.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from quoting.agent.attachments import READ_ATTACHMENT, attachment_lines, handle_read_attachment
from quoting.agent.directory import SUPPLIER_DIRECTORY, handle_directory
from quoting.agent.loop import Result, run_agent
from quoting.agent.notebook import UPDATE_NOTEBOOK, Notebook, handle_update
from quoting.agent.prompts import WORK_EVENT, WORK_EVENT_CONVERSATION
from quoting.agent.tools import DRAFT_EMAIL, READ_TOOLS
from quoting.agent.weight import CHARGEABLE_WEIGHT, handle_chargeable_weight
from quoting.world.client import MailboxClient

EVENT_TOOLS = READ_TOOLS + [READ_ATTACHMENT, SUPPLIER_DIRECTORY, CHARGEABLE_WEIGHT, DRAFT_EMAIL,
                            UPDATE_NOTEBOOK]
# context mode -> (system prompt, tools). The conversation is its own memory: no notebook tool.
CONTEXTS = {"notebook": (WORK_EVENT, EVENT_TOOLS),
            "conversation": (WORK_EVENT_CONVERSATION,
                             [t for t in EVENT_TOOLS if t is not UPDATE_NOTEBOOK])}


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


def opening_message(me: dict | None, event: dict, mail: dict, nb: Notebook | None,
                    attachments: str) -> str:
    """me: who we are (left out when it is already earlier in the conversation).
    nb: the notebook (left out in conversation mode)."""
    parts = []
    if me:
        actor = me["actor"]
        parts.append(f"We are {actor['organization']} ({', '.join(actor['owned_mailbox_domains'])}). "
                     f"Sending addresses: {', '.join(actor['available_senders'])}.")
    parts.append(f"Now: {event['date']}. Email being worked: {event['id']}.")
    if nb is not None:
        parts.append(f"\nNOTEBOOK (your memory of earlier emails)\n{nb.render()}")
    parts.append(f"\nNEW EMAIL\n{json.dumps(mail, indent=1, ensure_ascii=False)}")
    if attachments:
        parts.append(f"\nATTACHMENTS (open with read_attachment)\n{attachments}")
    return "\n".join(parts)


def _answer_dangling_tool_calls(history: list) -> None:
    """An event that stopped early can end on tool calls with no results, which the API
    rejects on the next request. Answer them, appending only (never edit the past)."""
    last = history[-1] if history else None
    if last and last["role"] == "assistant":
        ids = [b.id for b in last["content"] if b.type == "tool_use"]
        if ids:
            history.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": i, "is_error": True,
                 "content": "Not run: this email was closed."} for i in ids]})


def work_event(world: MailboxClient, nb: Notebook, released: dict, *, model: str, effort: str,
               history: list | None = None) -> tuple[Notebook, EventResult]:
    """Work one released event (the reply of next_event). Returns the new notebook.
    history: the conversation so far, in conversation mode; it grows in place."""
    event = released["event"]
    state = {"nb": nb, "changes": []}

    def update_notebook(args: dict) -> tuple[str, bool]:
        state["nb"], output, is_error = handle_update(state["nb"], args)
        if not is_error:
            state["changes"] += json.loads(output)["changed"]
        return output, is_error

    def supplier_directory(args: dict) -> tuple[str, bool]:
        # handle_directory returns a dict (check_server and run_real's dry run print it); the
        # loop needs JSON text, like the other handlers.
        result, is_error = handle_directory(world, args)
        return json.dumps(result, ensure_ascii=False), is_error

    drafts_before = {d["id"]: d for d in world.list_drafts()["items"]}
    conversation = history is not None
    if conversation:
        _answer_dangling_tool_calls(history)
    system, tools = CONTEXTS["conversation" if conversation else "notebook"]
    # "Who we are" goes in the first message of a conversation: every email in notebook mode
    # (history is None), only the first one in conversation mode (history is still empty).
    first_turn = not history
    user = opening_message(world.who_am_i() if first_turn else None, event,
                           released["current_mail"], None if conversation else nb,
                           attachment_lines(world, event["id"]))
    result = run_agent(world, system, user, tools, model=model, effort=effort,
                       name=f"event {event['id']}", history=history,
                       handlers={"update_notebook": update_notebook,
                                 "supplier_directory": supplier_directory,
                                 "read_attachment": lambda a: handle_read_attachment(world, a),
                                 "chargeable_weight": handle_chargeable_weight})

    drafts = [d for d in world.list_drafts()["items"] if drafts_before.get(d["id"]) != d]
    note = result.answer.strip() or "No note."
    if result.stop != "end_turn":                      # be honest about an unfinished event
        note = f"[stopped early: {result.stop}] {note}"
    closed = world.complete_event(event["id"], note)
    if "error" in closed:
        raise RuntimeError(f"could not close {event['id']}: {closed['error']}")

    return state["nb"], EventResult(event, user, nb.model_dump(), state["nb"].model_dump(),
                                    state["changes"], drafts, note, result)
