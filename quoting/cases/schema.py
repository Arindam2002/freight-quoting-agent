"""The shape of a case file.

A case has two halves:
- what the world shows the agent: actor, history_cutoff, history, events
- what only the checker reads: answer (the ground truth)

FakeWorld reads the first half by name and never touches `answer`.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Attachment(_Strict):
    id: str
    filename: str
    content_type: str
    data_b64: str           # the file's bytes, base64


class Mail(_Strict):
    id: str
    thread_id: str
    date: str               # ISO 8601, UTC, e.g. 2026-09-14T04:30:00+00:00
    from_email: str
    from_name: str
    to_emails: list[str]
    cc_emails: list[str] = []
    subject: str
    snippet: str            # first line of the body, like a mail client shows
    body: str
    attachments: list[Attachment] = []


class Actor(_Strict):
    """Same field names as the real who_am_i: organization, owned_mailbox_domains."""
    organization: str
    owned_mailbox_domains: list[str]
    available_senders: list[str]


class Supplier(_Strict):
    company: str
    email: str
    why: str                # how a human would know to ask them (for our own reading)


class Offer(_Strict):
    event_id: str
    supplier_email: str
    rate_per_kg: float
    min_kg: float
    currency: str
    total: float            # rate × max(chargeable, min_kg)
    status: Literal["current", "superseded", "never_received"]


class Answer(_Strict):
    case_secret: str        # random token; must never appear in anything the agent sees
    customer_email: str
    desk_senders: list[str]         # mailboxes the team actually used on this case
    shipment: dict
    chargeable_kg: float
    suppliers: list[Supplier]       # who the real team asked
    decoy_emails: list[str]         # plausible-looking suppliers that are wrong for this job
    rfq_by_event: str               # rate requests should be drafted at this event
    offers: list[Offer]
    correct_offer_event: str
    buy_total: float
    team_sell_total: float
    quote_events: list[str]         # a correct quote must be drafted at one of these (the gate)
    follow_up_events: list[str]     # events that need a reaction after the quote


class Case(_Strict):
    case_id: str
    note: str = ""
    actor: Actor
    history_cutoff: str
    history: list[Mail]
    events: list[Mail]
    answer: Answer
