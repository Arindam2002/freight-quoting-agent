"""The notebook: the agent's only memory from one email to the next.

Each event starts a fresh conversation, so whatever the agent learned is lost unless it
writes it here. The notebook lives in our code, not in the model. The agent changes it
only through update_notebook, with small typed edits that Pydantic checks:

    agent  --update_notebook({...})-->  NotebookEdit (validated)  -->  apply()  -->  Notebook
                                        bad edit? error goes back to the model, notebook unchanged

Every entry carries `source`: the id of the email it came from. That provenance later
becomes the evidence_ids on drafts.
"""

from __future__ import annotations

import copy
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- What the notebook holds -------------------------------------------------------------

class ShipmentFacts(Strict):
    origin: str | None = None
    destination: str | None = None
    mode: str | None = Field(None, description="air, sea, road, courier")
    gross_kg: float | None = None
    chargeable_kg: float | None = None
    pieces: int | None = None
    dimensions: str | None = Field(None, description="as written, e.g. '4 x 60x40x40 cm'")
    commodity: str | None = None
    ready_date: str | None = None
    terms: str | None = Field(None, description="incoterm or scope, e.g. 'airport to airport'")


class Shipment(ShipmentFacts):
    sources: list[str] = []


class Customer(Strict):
    company: str
    email: str
    name: str | None = None
    source: str


class Supplier(Strict):
    company: str
    email: str
    why: str = Field(description="the evidence in one line, e.g. 'quoted PNQ-KWI air in July'")
    source: str


class RateRequest(Strict):
    to: str = Field(description="supplier email")
    event_id: str = Field(description="the event during which the request was drafted")
    draft_id: str


class NewOffer(Strict):
    supplier_email: str
    rate_per_kg: float
    currency: str = "USD"
    min_kg: float | None = None
    total: float | None = Field(None, description="total buy price if stated or computed")
    valid_until: str | None = None
    terms: str | None = None
    supersedes: str | None = Field(None, description="id of an earlier offer this one revises; "
                                                     "that offer is marked superseded")
    source: str


class Offer(NewOffer):
    id: str
    status: Literal["current", "superseded"] = "current"


class Quote(Strict):
    draft_id: str
    offer_id: str = Field(description="must be a current offer")
    buy: float
    sell: float
    currency: str = "USD"
    event_id: str


class TeamAction(Strict):
    text: str = Field(description="e.g. 'Neha asked Falcon for a rate'")
    source: str


class Notebook(Strict):
    shipment: Shipment = Shipment()
    customer: Customer | None = None
    suppliers: list[Supplier] = []
    requests: list[RateRequest] = []
    offers: list[Offer] = []
    quote: Quote | None = None
    team_actions: list[TeamAction] = []
    open_questions: list[str] = []

    def offer(self, offer_id: str) -> Offer:
        for o in self.offers:
            if o.id == offer_id:
                return o
        raise ValueError(f"no offer {offer_id!r}; known: {[o.id for o in self.offers] or 'none'}")

    def render(self) -> str:
        """The notebook as compact text, for the first message of each event."""
        s = self.shipment
        lines = []
        facts = [f"{k}={v}" for k, v in s.model_dump(exclude={"sources"}).items() if v is not None]
        if facts:
            lines.append(f"SHIPMENT {' '.join(facts)} [from {', '.join(s.sources)}]")
        if self.customer:
            c = self.customer
            name = f" {c.name}" if c.name else ""
            lines.append(f"CUSTOMER {c.company} <{c.email}>{name} [{c.source}]")
        for p in self.suppliers:
            lines.append(f"SUPPLIER {p.company} <{p.email}>: {p.why} [{p.source}]")
        for r in self.requests:
            lines.append(f"RATE REQUEST to {r.to} at {r.event_id}, draft {r.draft_id}")
        for o in self.offers:
            extra = "".join([f", min {o.min_kg:g} kg" if o.min_kg else "",
                             f", total {o.total:g}" if o.total else "",
                             f", valid until {o.valid_until}" if o.valid_until else "",
                             f", {o.terms}" if o.terms else ""])
            lines.append(f"OFFER {o.id} {o.status.upper()} {o.supplier_email} "
                         f"{o.currency} {o.rate_per_kg:g}/kg{extra} [{o.source}]")
        if self.quote:
            q = self.quote
            lines.append(f"QUOTE draft {q.draft_id} from {q.offer_id}: buy {q.buy:g}, "
                         f"sell {q.sell:g} {q.currency}, drafted at {q.event_id}")
        for t in self.team_actions:
            lines.append(f"TEAM {t.text} [{t.source}]")
        for q in self.open_questions:
            lines.append(f"OPEN {q}")
        return "\n".join(lines) or "(empty: nothing recorded yet)"


# ---- How the agent changes it -------------------------------------------------------------

class ShipmentPatch(ShipmentFacts):
    """Only the fields you give change. `source` says which email they came from."""
    source: str


class OfferStatus(Strict):
    id: str
    status: Literal["current", "superseded"]


class NotebookEdit(Strict):
    """One update. Every part is optional; give only what changed. All or nothing: if any
    part is invalid, nothing is applied and the error says why."""
    shipment: ShipmentPatch | None = None
    customer: Customer | None = None
    add_suppliers: list[Supplier] = Field([], description="same email again updates the entry")
    drop_suppliers: list[str] = Field([], description="emails to remove")
    add_requests: list[RateRequest] = []
    add_offers: list[NewOffer] = Field([], description="ids o1, o2, ... are assigned for you")
    mark_offers: list[OfferStatus] = []
    quote: Quote | None = Field(None, description="replaces any earlier quote")
    add_team_actions: list[TeamAction] = []
    open_questions: list[str] | None = Field(None, description="replaces the whole list")


def apply(nb: Notebook, edit: NotebookEdit) -> tuple[Notebook, list[str]]:
    """Apply an edit to a copy of the notebook. Returns (new notebook, what changed).
    Raises ValueError, leaving the original untouched, if the edit breaks a rule."""
    nb = copy.deepcopy(nb)
    changes: list[str] = []

    if edit.shipment:
        given = edit.shipment.model_dump(exclude={"source"}, exclude_none=True)
        for k, v in given.items():
            setattr(nb.shipment, k, v)
        if edit.shipment.source not in nb.shipment.sources:
            nb.shipment.sources.append(edit.shipment.source)
        changes.append(f"shipment: {', '.join(given) or 'no fields'}")

    if edit.customer:
        nb.customer = edit.customer
        changes.append(f"customer: {edit.customer.email}")

    for s in edit.add_suppliers:
        old = [i for i, p in enumerate(nb.suppliers) if p.email.lower() == s.email.lower()]
        if old:
            nb.suppliers[old[0]] = s
            changes.append(f"supplier updated: {s.email}")
        else:
            nb.suppliers.append(s)
            changes.append(f"supplier added: {s.email}")

    for email in edit.drop_suppliers:
        kept = [p for p in nb.suppliers if p.email.lower() != email.lower()]
        if len(kept) == len(nb.suppliers):
            raise ValueError(f"drop_suppliers: no supplier {email!r}")
        nb.suppliers = kept
        changes.append(f"supplier dropped: {email}")

    for r in edit.add_requests:
        nb.requests.append(r)
        changes.append(f"rate request: {r.to}")

    for new in edit.add_offers:
        offer = Offer(id=f"o{len(nb.offers) + 1}", **new.model_dump())
        if new.supersedes:
            nb.offer(new.supersedes).status = "superseded"
            changes.append(f"{new.supersedes} superseded by {offer.id}")
        nb.offers.append(offer)
        changes.append(f"offer {offer.id}: {offer.supplier_email} {offer.currency} {offer.rate_per_kg:g}/kg")

    for m in edit.mark_offers:
        nb.offer(m.id).status = m.status
        changes.append(f"{m.id} -> {m.status}")

    if edit.quote:
        if nb.offer(edit.quote.offer_id).status != "current":
            raise ValueError(f"quote: offer {edit.quote.offer_id} is superseded; quote from a current offer")
        if edit.quote.sell < edit.quote.buy:
            raise ValueError(f"quote: sell {edit.quote.sell:g} is below buy {edit.quote.buy:g}")
        nb.quote = edit.quote
        changes.append(f"quote: {edit.quote.draft_id} from {edit.quote.offer_id}, sell {edit.quote.sell:g}")

    for t in edit.add_team_actions:
        nb.team_actions.append(t)
        changes.append(f"team: {t.text}")

    if edit.open_questions is not None:
        nb.open_questions = edit.open_questions
        changes.append(f"open questions: {len(edit.open_questions)}")

    return nb, changes


# ---- The tool -----------------------------------------------------------------------------

def _inline(schema: dict) -> dict:
    """Pydantic puts nested models under $defs and points at them with $ref. Copy each one
    into place so the tool schema is a single plain tree."""
    defs = schema.pop("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            return {k: walk(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


UPDATE_NOTEBOOK = {
    "name": "update_notebook",
    "description": (
        "Record what you learned in the notebook, your only memory between emails: the next "
        "email starts a fresh conversation that shows only the notebook. Give only what changed. "
        "Cite the email id each fact came from in `source`. When an offer revises an earlier one, "
        "add it with `supersedes` set to the old offer id. A quote must use a current offer. "
        "All or nothing: an invalid edit changes nothing and returns the reason."
    ),
    "input_schema": _inline(NotebookEdit.model_json_schema()),
}


def handle_update(nb: Notebook, args: dict) -> tuple[Notebook, str, bool]:
    """Run update_notebook. Returns (notebook, tool output as JSON, is_error)."""
    try:
        new, changes = apply(nb, NotebookEdit.model_validate(args))
    except ValidationError as e:
        problems = [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
        return nb, json.dumps({"error": "invalid edit, nothing changed", "problems": problems}), True
    except ValueError as e:
        return nb, json.dumps({"error": f"{e}; nothing changed"}), True
    return new, json.dumps({"changed": changes}), False
