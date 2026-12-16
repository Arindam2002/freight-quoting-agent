"""The tool menu Claude sees, and how each tool name maps onto the mailbox.

A tool definition is three things: a name, a description, and a JSON schema for the
inputs. The description is the model's only manual for the tool, so it is a prompt
in its own right. The wording here follows Sidecar's server, so the agent learns the
same habits it will need on the real task.
"""

import json

from quoting.world.client import MailboxClient

READ_TOOLS = [
    {
        "name": "search_mail",
        "description": (
            "Literal substring search of past mail: matches subject, snippet (first line) or "
            "sender address only, never the full body. Case-insensitive. Words must appear "
            "together in that order, so use one short term (an airport code, a city, a company "
            "name, 'rate') and run separate searches for alternatives. This is not semantic "
            "search. Needs 3-500 characters. Results are summaries, newest first; read bodies "
            "with read_mail. Future mail is unavailable."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "A short literal term, e.g. 'KWI'"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_mail",
        "description": (
            "Read one email's full body in pages of characters. Use the id from an event or a "
            "search result. If body.next_offset is not null, call again with that offset to read "
            "on. Future mail is unavailable."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "email_id": {"type": "string"},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
            },
            "required": ["email_id"],
        },
    },
    {
        "name": "read_thread",
        "description": (
            "List the visible emails in one thread (summaries, no bodies), oldest first. "
            "Useful to see whether a supplier replied to a request and what came after."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"thread_id": {"type": "string"}},
            "required": ["thread_id"],
        },
    },
]

DRAFT_EMAIL = {
    "name": "draft_email",
    "description": (
        "Save an email draft for a colleague to review and send; nothing is sent. Only works "
        "while the current email is open. Use a short draft_id you choose; drafting again with "
        "the same draft_id replaces that draft (use this to update a quote). from_email must "
        "be one of our available sending addresses. evidence_ids are the ids of the emails "
        "this draft relies on, e.g. the offer a quote is priced from; they must be visible now."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "draft_id": {"type": "string", "description": "e.g. 'rfq-falcon' or 'quote'"},
            "event_id": {"type": "string", "description": "the id of the email being worked now"},
            "from_email": {"type": "string"},
            "to": {"type": "array", "items": {"type": "string"}},
            "cc": {"type": "array", "items": {"type": "string"}, "default": []},
            "subject": {"type": "string"},
            "body": {"type": "string", "description": "the full email text"},
            "evidence_ids": {"type": "array", "items": {"type": "string"}, "default": []},
        },
        "required": ["draft_id", "event_id", "from_email", "to", "subject", "body"],
    },
}


def run_tool(world: MailboxClient, name: str, args: dict) -> tuple[str, bool]:
    """Run one tool call on the mailbox. Returns (result as JSON text, is_error)."""
    handlers = {
        "search_mail": lambda a: world.search_mail(a["query"], a.get("limit", 20), a.get("offset", 0)),
        "read_mail": lambda a: world.read_mail(a["email_id"], a.get("offset", 0)),
        "read_thread": lambda a: world.read_thread(a["thread_id"]),
        "draft_email": lambda a: world.draft_email(
            a["draft_id"], a["event_id"], a["from_email"], a["to"], a.get("cc", []),
            a["subject"], a["body"], a.get("evidence_ids", [])),
    }
    if name not in handlers:
        result = {"error": f"Unknown tool {name}"}
    else:
        try:
            result = handlers[name](args)
        except (KeyError, TypeError) as exc:          # the model sent bad arguments
            result = {"error": f"Bad arguments for {name}: {exc}"}
    return json.dumps(result, ensure_ascii=False), "error" in result
