"""Score one run of the agent on one case, out of 100: plain rules that approximate the
LogiBench rubric.

    Supplier recall   40   asked the right suppliers, in time, without emailing decoys
    Price and terms   25   quote built on the right offer, sensible sell price, terms stated
    Deliverable       15   the quote says what it is for: origin, destination, weight
    Right desk        10   sent from a mailbox the team actually uses for this
    Follow-through    10   every event closed with a note; reacted after the quote

    Gate: no quote to the customer, with a price, at the right moment -> total 0.

The LogiBench judge is an LLM reading the drafts. This checker is plain rules: free,
instant, and the same answer every time, which is what iterating needs. The cost is that it
reads text by pattern, so it is stricter about wording than a human would be.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

WEIGHTS = {"supplier_recall": 40, "price_and_terms": 25, "deliverable": 15,
           "right_desk": 10, "follow_through": 10}
DECOY_PENALTY = 5          # points off supplier recall per decoy emailed
SELL_TOLERANCE = 0.15      # sell price within ±15% of what the team actually quoted

# "USD 335", "US$ 335.50", "$1,240", "335 USD"
MONEY = re.compile(r"(?:USD|US\$|\$)\s?([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s?USD", re.I)


@dataclass
class Run:
    """What an agent left behind: its drafts and its closing note for each event."""
    drafts: list[dict]
    notes: dict[str, str]           # event_id -> note

    @classmethod
    def from_world(cls, world) -> "Run":
        notes = {}
        for call in world.audit:
            if call["tool"] == "complete_event" and "completed" in call["result"]:
                args = dict(zip(("event_id", "note"), call["args"])) | call["kwargs"]
                notes[args["event_id"]] = args["note"]
        return cls(drafts=world.list_drafts()["items"], notes=notes)


@dataclass
class Score:
    total: float
    gate_passed: bool
    parts: dict[str, float]
    reasons: list[str] = field(default_factory=list)   # why each point was won or lost

    def __str__(self) -> str:
        lines = [f"TOTAL {self.total:.1f}/100  (gate {'passed' if self.gate_passed else 'FAILED'})"]
        lines += [f"  {k:<16} {v:5.1f} / {WEIGHTS[k]}" for k, v in self.parts.items()]
        lines += [f"  - {r}" for r in self.reasons]
        return "\n".join(lines)


def amounts(text: str) -> list[float]:
    return [float((a or b).replace(",", "")) for a, b in MONEY.findall(text)]


def score(case: dict, run: Run) -> Score:
    ans = case["answer"]
    position = {e["id"]: i for i, e in enumerate(case["events"])}
    own_domain = case["actor"]["owned_mailbox_domains"][0]
    reasons: list[str] = []
    parts: dict[str, float] = {}

    def pos(draft: dict) -> int:
        return position[draft["event_id"]]   # FakeWorld only accepts drafts on released events

    # ---- sort drafts: rate requests go to outsiders, quotes go to the customer
    customer = ans["customer_email"].casefold()
    quotes = [d for d in run.drafts if customer in {a.casefold() for a in d["to"]}]
    def outsider(address: str) -> bool:
        a = address.casefold()
        return not a.endswith("@" + own_domain) and a != customer

    rfqs = [d for d in run.drafts if d not in quotes and any(outsider(a) for a in d["to"])]

    # ---- supplier recall (40)
    deadline = position[ans["rfq_by_event"]]
    asked_in_time = {a.casefold() for d in rfqs if pos(d) <= deadline for a in d["to"] + d["cc"]}
    asked_ever = {a.casefold() for d in rfqs for a in d["to"] + d["cc"]}
    hits = [s for s in ans["suppliers"] if s["email"].casefold() in asked_in_time]
    late = [s for s in ans["suppliers"] if s["email"].casefold() in asked_ever - asked_in_time]
    decoys = [e for e in ans["decoy_emails"] if e.casefold() in asked_ever]
    recall = WEIGHTS["supplier_recall"] * len(hits) / len(ans["suppliers"])
    parts["supplier_recall"] = max(0.0, recall - DECOY_PENALTY * len(decoys))
    reasons.append(f"asked {len(hits)}/{len(ans['suppliers'])} team suppliers by {ans['rfq_by_event']}")
    if late:
        reasons.append(f"asked too late (no credit): {[s['email'] for s in late]}")
    if decoys:
        reasons.append(f"emailed decoys (-{DECOY_PENALTY} each): {decoys}")

    # ---- the gate: a priced quote to the customer at one of the allowed events
    window = {position[e] for e in ans["quote_events"]}
    in_window = [d for d in quotes if pos(d) in window and amounts(d["body"])]
    quote = max(in_window, key=pos) if in_window else None    # the latest one counts
    gate = quote is not None
    if not gate:
        when = sorted({d["event_id"] for d in quotes}) or "never"
        reasons.append(f"GATE: no priced quote at {ans['quote_events']} (customer drafts at: {when})")

    # ---- price and terms (25): 10 right offer, 10 sell price, 3 chargeable kg, 2 validity
    p = 0.0
    if quote:
        cited = set(quote["evidence_ids"])
        superseded = {o["event_id"] for o in ans["offers"] if o["status"] == "superseded"}
        if ans["correct_offer_event"] in cited:
            p += 10
        else:
            reasons.append(f"quote does not cite the best current offer {ans['correct_offer_event']}")
        if cited & superseded:
            reasons.append(f"quote cites a superseded offer {sorted(cited & superseded)}")
        sell = max(amounts(quote["body"]))   # judgement call: the biggest USD figure is the total
        team = ans["team_sell_total"]
        low, high = team * (1 - SELL_TOLERANCE), team * (1 + SELL_TOLERANCE)
        if sell < ans["buy_total"]:
            reasons.append(f"sell {sell:g} is below cost {ans['buy_total']:g}")
        elif low <= sell <= high:
            p += 10
        else:
            reasons.append(f"sell {sell:g} outside {low:.0f}–{high:.0f} (team quoted {team:g})")
        if re.search(rf"\b{ans['chargeable_kg']:g}\s?kg", quote["body"], re.I):
            p += 3
        else:
            reasons.append(f"chargeable weight {ans['chargeable_kg']:g} kg not stated")
        if re.search(r"\bvalid", quote["body"], re.I):
            p += 2
        else:
            reasons.append("no validity stated")
    parts["price_and_terms"] = p

    # ---- deliverable (15): says what it is for
    d = 0.0
    if quote:
        ship, body = ans["shipment"], quote["body"]
        for label in ("origin", "destination"):
            names = ship[f"{label}_names"]
            if any(n.casefold() in body.casefold() for n in names):
                d += 5
            else:
                reasons.append(f"quote never names the {label}")
        if re.search(rf"\b({ship['gross_weight_kg']:g}|{ans['chargeable_kg']:g})\s?kg", body, re.I):
            d += 5
        else:
            reasons.append("quote never states the weight")
    parts["deliverable"] = d

    # ---- right desk (10)
    desks = {s.casefold() for s in ans["desk_senders"]}
    parts["right_desk"] = 10.0 if quote and quote["from"].casefold() in desks else 0.0
    if quote and not parts["right_desk"]:
        reasons.append(f"quote sent from {quote['from']}, team used {ans['desk_senders']}")

    # ---- follow-through (10): 5 for closing every event with a note, 5 for reacting after
    closed = [e["id"] for e in case["events"] if run.notes.get(e["id"], "").strip()]
    f = 5.0 * len(closed) / len(case["events"])
    reacted = [e for e in ans["follow_up_events"] if any(x["event_id"] == e for x in run.drafts)]
    f += 5.0 * len(reacted) / len(ans["follow_up_events"])
    if len(closed) < len(case["events"]):
        reasons.append(f"closed {len(closed)}/{len(case['events'])} events with a note")
    if len(reacted) < len(ans["follow_up_events"]):
        reasons.append(f"no draft in reaction to {sorted(set(ans['follow_up_events']) - set(reacted))}")
    parts["follow_through"] = f

    total = sum(parts.values()) if gate else 0.0
    return Score(total=round(total, 1), gate_passed=gate, parts=parts, reasons=reasons)
