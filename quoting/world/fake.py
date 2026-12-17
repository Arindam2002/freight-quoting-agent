"""FakeWorld: a local copy of the rules of Sidecar's `forwarder_bench` server.

It replays a case file one email at a time and enforces the same rules as
LogiBench's world.py, so development scores mean the same thing as scores on the
real task:

1. Time lock. Only history (mail before the cutoff) and events already
   released are visible. Anything later reads as "Message unavailable".
2. Literal search. A case-insensitive substring match on subject, snippet and
   sender only, never on the body.
3. Drafts only for the current, still-open event, only from the company's own
   sending accounts, and citing only emails already visible.

Simplification: the LogiBench server also shows an event that arrives within
one second of the current one. FakeWorld ignores that; it matters little for the
synthetic cases.
"""

import base64
import functools

# Fields shown in search results and thread listings: a summary, never the body.
SUMMARY_FIELDS = ("id", "thread_id", "date", "subject", "from_email", "from_name",
                  "to_emails", "cc_emails", "snippet", "has_attachments")


def returns_errors(method):
    """Turn a ValueError into {"error": ...}, the way the LogiBench server's `call` does."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            result = method(self, *args, **kwargs)
        except ValueError as exc:
            result = {"error": str(exc)}
        self.audit.append({"tool": method.__name__, "args": args, "kwargs": kwargs, "result": result})
        return result
    return wrapper


def addresses(emails: list[str]) -> list[dict]:
    """The LogiBench server returns recipients as {"email", "name"} objects, not bare strings."""
    return [{"email": e, "name": ""} for e in emails]


def summary(mail: dict) -> dict:
    out = {key: mail[key] for key in SUMMARY_FIELDS if key in mail}
    out["has_attachments"] = bool(mail.get("attachments"))
    for key in ("to_emails", "cc_emails"):
        out[key] = addresses(mail.get(key, []))
    return out


class FakeWorld:
    def __init__(self, case: dict):
        self.actor = case["actor"]
        self.history_cutoff = case["history_cutoff"]
        self.history = sorted(case["history"], key=lambda m: m["date"])
        self.events = case["events"]  # already in arrival order
        self._check_case()

        self.cursor = -1        # index of the newest released event; -1 = none yet
        self.pending = False    # True while the current event is open
        self.drafts: dict[str, dict] = {}
        self.audit: list[dict] = []  # every tool call and its result, for traces

    def _check_case(self) -> None:
        if any(m["date"] >= self.history_cutoff for m in self.history):
            raise ValueError("History mail must be dated before the history cutoff")
        dates = [e["date"] for e in self.events]
        if dates != sorted(dates) or (dates and dates[0] < self.history_cutoff):
            raise ValueError("Events must be in date order, at or after the cutoff")
        ids = [m["id"] for m in self.history + self.events]
        if len(ids) != len(set(ids)):
            raise ValueError("Email IDs must be unique")

    # ---- what is visible right now -------------------------------------

    def _visible_events(self) -> list[dict]:
        return self.events[: self.cursor + 1]

    def _find_visible(self, email_id: str) -> dict:
        """The one place the time lock lives: every read goes through here."""
        for mail in self.history + self._visible_events():
            if mail["id"] == email_id:
                return mail
        # Unknown and not-yet-arrived look identical, so nothing leaks.
        raise ValueError("Message unavailable")

    def _business_clock(self) -> str:
        return self.events[self.cursor]["date"] if self.cursor >= 0 else self.history_cutoff

    # ---- the tools -----------------------------------------------------

    @returns_errors
    def who_am_i(self) -> dict:
        return {"actor": self.actor, "history_cutoff": self.history_cutoff,
                "business_clock": self._business_clock(),
                "mode": "capture_only", "delivery": "Drafts are saved locally; nothing is sent."}

    @returns_errors
    def next_event(self) -> dict:
        if not self.pending:          # the previous event was completed: move on
            if self.cursor + 1 >= len(self.events):
                return {"done": True}
            self.cursor += 1
        # If the event is still open, the same one is returned again.
        self.pending = True
        event = self.events[self.cursor]
        return {"done": False, "event": summary(event), "current_mail": self._page(event, 0, 4000)}

    @returns_errors
    def complete_event(self, event_id: str, note: str) -> dict:
        if self.cursor < 0 or self.events[self.cursor]["id"] != event_id:
            raise ValueError("Only the current released event can be completed")
        if not note.strip():
            raise ValueError("Record what was done or why no action was needed")
        self.pending = False
        return {"completed": event_id}

    @returns_errors
    def search_mail(self, query: str, limit: int = 20, offset: int = 0) -> dict:
        if not 1 <= limit <= 50 or offset < 0:
            raise ValueError("Use a nonempty search, limit 1–50 and nonnegative offset")
        if not 3 <= len(query.strip()) <= 500:
            raise ValueError("Search needs 3–500 characters for indexed literal matching")
        needle = query.strip().casefold()

        def matches(mail: dict) -> bool:
            return any(needle in str(mail.get(f, "")).casefold()
                       for f in ("subject", "snippet", "from_email"))

        # History is newest first, like LogiBench's SQL (ORDER BY date DESC).
        hits = [summary(m) for m in reversed(self.history) if matches(m)]
        released = [summary(e) for e in self._visible_events() if matches(e)]
        return {
            "history": {"items": hits[offset:offset + limit],
                        "next_offset": offset + limit if len(hits) > offset + limit else None,
                        "search_fields": ["subject", "snippet", "from_email"]},
            "released_events": released[offset:offset + limit],
            "released_next_offset": offset + limit if len(released) > offset + limit else None,
        }

    @returns_errors
    def read_mail(self, email_id: str, offset: int = 0, limit: int = 4000) -> dict:
        return self._page(self._find_visible(email_id), offset, limit)

    @returns_errors
    def read_thread(self, thread_id: str, limit: int = 20, offset: int = 0) -> dict:
        if not thread_id or not 1 <= limit <= 50 or offset < 0:
            raise ValueError("Use a thread ID, limit 1–50 and nonnegative offset")
        # LogiBench's shape: past mail and released events listed separately, each oldest first.
        old = [summary(m) for m in self.history if m.get("thread_id") == thread_id]
        new = [summary(e) for e in self._visible_events() if e.get("thread_id") == thread_id]
        return {"history": {"items": old[offset:offset + limit],
                            "next_offset": offset + limit if len(old) > offset + limit else None},
                "released_events": new[offset:offset + limit],
                "released_next_offset": offset + limit if len(new) > offset + limit else None}

    @returns_errors
    def draft_email(self, draft_id: str, event_id: str, from_email: str, to: list[str],
                    cc: list[str], subject: str, body: str, evidence_ids: list[str]) -> dict:
        if (self.cursor < 0 or not self.pending
                or self.events[self.cursor]["id"] != event_id):
            raise ValueError("Draft actions require the current pending event")
        if not draft_id.strip() or not to or not subject.strip() or not body.strip():
            raise ValueError("A draft needs an ID, recipients, subject and full body")
        senders = {s.casefold() for s in self.actor["available_senders"]}
        if from_email.casefold() not in senders:
            raise ValueError("Choose a sending account available to this forwarder")
        if any("@" not in a or "\n" in a or "\r" in a for a in to + cc):
            raise ValueError("Recipients must be email addresses")
        for email_id in evidence_ids:
            self._find_visible(email_id)   # citing future mail fails here
        draft = {"id": draft_id, "event_id": event_id, "status": "draft",
                 "from": from_email, "to": to, "cc": cc,
                 "subject": subject, "body": body, "evidence_ids": evidence_ids}
        self.drafts[draft_id] = draft      # same ID again = overwrite, as on LogiBench
        return draft

    @returns_errors
    def list_drafts(self) -> dict:
        return {"items": [self.drafts[k] for k in sorted(self.drafts)]}

    @returns_errors
    def list_documents(self, email_id: str, limit: int = 20, offset: int = 0) -> dict:
        if not 1 <= limit <= 50 or offset < 0:
            raise ValueError("Use limit 1–50 and nonnegative offset")
        docs = self._find_visible(email_id).get("attachments", [])
        items = [{"id": d["id"], "filename": d["filename"], "content_type": d["content_type"],
                  "size": len(base64.b64decode(d["data_b64"]))} for d in docs]
        return {"available": True, "items": items[offset:offset + limit],
                "next_offset": offset + limit if len(items) > offset + limit else None}

    @returns_errors
    def download_document(self, document_id: str) -> dict:
        for mail in self.history + self._visible_events():
            for d in mail.get("attachments", []):
                if d["id"] == document_id:
                    return {"filename": d["filename"], "data": base64.b64decode(d["data_b64"])}
        raise ValueError("Document unavailable")

    # ---- helpers -------------------------------------------------------

    @staticmethod
    def _page(mail: dict, offset: int, limit: int) -> dict:
        """Same shape as LogiBench's readable_page: an envelope plus a slice of the body."""
        if offset < 0 or not 1 <= limit <= 8000:
            raise ValueError("Use a nonnegative character offset and limit 1–8000")
        text = mail.get("body", "")
        envelope = {k: mail[k] for k in ("id", "thread_id", "date", "subject", "from_email",
                                         "from_name") if k in mail}
        envelope |= {k: addresses(mail.get(k, [])) for k in ("to_emails", "cc_emails")}
        return {"envelope": envelope,
                "body": {"text": text[offset:offset + limit], "offset": offset,
                         "next_offset": offset + limit if offset + limit < len(text) else None,
                         "total_characters": len(text)}}
