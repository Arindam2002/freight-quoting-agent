"""Generate a synthetic replay case: an inbox history, a timeline of events, and the answer.

No language model is used. Everything comes from templates and a seeded random
generator, so:
- it is free to regenerate as often as we like;
- the same seed always gives the same case (a score change means the agent changed);
- the answer key is written by the same code that writes the emails, so it is exact.

Shape `air_revision` copies the trap in Sidecar's real case: a supplier sends an
offer, then revises it the next morning. The quote must use the revised price.
With in_attachment=True the customer's email only says "see attached": the destination,
pieces, weight and dims are in a packing-list PDF, as in the real case.
"""

from __future__ import annotations

import base64
import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from quoting.cases.pdf import text_pdf
from quoting.cases.schema import Case

# ---------------------------------------------------------------- the cast (all invented)

COMPANY = "Kestrel Cargo India Pvt Ltd"
DOMAIN = "kestrelcargo.example"


@dataclass(frozen=True)
class Person:
    name: str
    email: str
    company: str


DESK = Person("Export Desk", f"export@{DOMAIN}", COMPANY)        # where customers write
NEHA = Person("Neha Patil", f"neha.patil@{DOMAIN}", COMPANY)      # air pricing, Gulf
ROHAN = Person("Rohan Desai", f"rohan.desai@{DOMAIN}", COMPANY)   # air pricing, Europe
ACCOUNTS = Person("Accounts", f"accounts@{DOMAIN}", COMPANY)
OPS = Person("Operations", f"ops@{DOMAIN}", COMPANY)
PRICING = Person("Pricing", f"pricing@{DOMAIN}", COMPANY)
STAFF = [DESK, NEHA, ROHAN, ACCOUNTS, OPS, PRICING]

# Overseas agents and co-loaders who can quote air freight.
SUPPLIER_POOL = [
    ("Falcon Air Logistics", "falconairlog.example", "Imran Shaikh"),
    ("Desert Wings Cargo", "desertwings.example", "Fatima Al-Sayed"),
    ("Orbit Freight Services", "orbitfreight.example", "Vikram Nair"),
    ("Crescent Global Cargo", "crescentglobal.example", "Yusuf Rahman"),
    ("Skyline Consolidators", "skylineconsol.example", "Anita Rao"),
    ("Meridian Air Express", "meridianair.example", "Karan Malhotra"),
    ("BlueDhow Logistics", "bluedhow.example", "Omar Haddad"),
    ("Westgate Forwarding", "westgatefwd.example", "Priya Menon"),
]
SEA_DECOY = Person("Gulf Ocean Lines", "rates@gulfoceanlines.example", "Gulf Ocean Lines")

CUSTOMERS = [
    ("Sahyadri Pumps Pvt Ltd", "sahyadripumps.example", "Amit Joshi", "pump spares"),
    ("Deccan Spices Export", "deccanspices.example", "Lakshmi Iyer", "spice samples"),
    ("Indus Auto Parts", "indusauto.example", "Rajesh Kumar", "auto parts"),
    ("Kaveri Textiles", "kaveritex.example", "Meena Sharma", "garment samples"),
    ("Nashik Valves Ltd", "nashikvalves.example", "Suresh Patil", "valves and fittings"),
    ("Konkan Electricals", "konkanelec.example", "Farhan Qureshi", "electrical panels"),
]

INDIA = {"PNQ": ["Pune", "PNQ"], "BOM": ["Mumbai", "BOM"], "MAA": ["Chennai", "MAA"],
         "BLR": ["Bengaluru", "BLR", "Bangalore"]}
GULF = {"DXB": ["Dubai", "DXB"], "KWI": ["Kuwait", "KWI"], "DOH": ["Doha", "DOH"],
        "BAH": ["Bahrain", "BAH"], "RUH": ["Riyadh", "RUH"]}
EUROPE = {"FRA": ["Frankfurt", "FRA"], "AMS": ["Amsterdam", "AMS"], "LHR": ["London", "LHR"]}


def person_email(name: str, domain: str) -> str:
    first, last = name.lower().replace("-", "").split()[:2]
    return f"{first}.{last}@{domain}"


# ---------------------------------------------------------------- building mail


class Builder:
    """Collects emails; IDs are assigned at the end, in date order."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.mails: list[dict] = []
        self.thread_count = 0

    def thread(self) -> str:
        self.thread_count += 1
        return f"t-{self.thread_count:04d}"

    def mail(self, when: datetime, sender: Person, to: list[str], subject: str, body: str,
             thread_id: str, cc: list[str] | None = None) -> dict:
        lines = [ln for ln in body.splitlines() if ln.strip()]
        first = lines[1] if lines[0].endswith(",") and len(lines) > 1 else lines[0]  # skip "Dear X,"
        m = {"thread_id": thread_id, "date": iso(when), "from_email": sender.email,
             "from_name": sender.name, "to_emails": to, "cc_emails": cc or [],
             "subject": subject, "snippet": first[:120], "body": body}
        self.mails.append(m)
        return m


def iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat()


def sign(p: Person) -> str:
    return f"\n\nRegards,\n{p.name}\n{p.company}"


def place(rng: random.Random, table: dict, code: str) -> str:
    return rng.choice(table[code])


# ---------------------------------------------------------------- history


def supplier_quote_thread(b: Builder, when: datetime, asker: Person, sup: Person,
                          origin: str, dest: str, dest_table: dict) -> None:
    """Our staff ask a supplier for a rate; the supplier replies. The usual pattern."""
    rng = b.rng
    o, d = place(rng, INDIA, origin), place(rng, dest_table, dest)
    kg = rng.randint(40, 600)
    t = b.thread()
    subject = rng.choice([f"Rate request {origin}-{dest} air {kg}kg",
                          f"Air rate needed {o} to {d}",
                          f"RFQ: {o} - {d} by air, {kg} kg"])
    b.mail(when, asker, [sup.email], subject,
           f"Dear {sup.name.split()[0]},\n"
           f"Please share your best air rate {o} to {d}, {kg} kg general cargo, ready this week."
           + sign(asker), t)
    rate = round(rng.uniform(1.6, 3.4), 2)
    b.mail(when + timedelta(hours=rng.randint(2, 30)), sup, [asker.email], f"RE: {subject}",
           f"Dear {asker.name.split()[0]},\n"
           f"Please find our rate for {o}-{d}: USD {rate}/kg, min 45 kg, "
           f"valid {rng.choice([7, 10, 14])} days."
           + sign(sup), t)


def closing_notice(b: Builder, when: datetime, sup: Person) -> None:
    b.mail(when, sup, [PRICING.email], "Business update",
           "Dear partners,\nPlease note we are closing our Middle East air desk from next month. "
           "We will continue to serve Europe and the Americas."
           + sign(sup), b.thread())


def sea_newsletter(b: Builder, when: datetime) -> None:
    month = when.strftime("%B")
    b.mail(when, SEA_DECOY, [PRICING.email], f"FCL rates Nhava Sheva - Jebel Ali (Dubai) {month}",
           f"Dear customer,\nOur {month} ocean FCL rates to Jebel Ali, Dammam and Shuwaikh (Kuwait) "
           "are attached. 20GP from USD 450, 40HC from USD 780."
           + sign(SEA_DECOY), b.thread())


def noise(b: Builder, when: datetime) -> None:
    """One email (or a short thread) that has nothing to do with the case."""
    rng = b.rng
    kind = rng.choice(["customer", "customer", "invoice", "booking", "internal", "newsletter", "spam"])
    t = b.thread()
    if kind == "customer":
        name, dom, contact, goods = rng.choice(CUSTOMERS)
        cust = Person(contact, person_email(contact, dom), name)
        dest = rng.choice(list(EUROPE) + ["SIN", "JFK"])
        subject = f"Enquiry: {goods} to {dest}"
        b.mail(when, cust, [DESK.email], subject,
               f"Hello,\nPlease quote {goods} to {dest}, about {rng.randint(50, 900)} kg." + sign(cust), t)
        b.mail(when + timedelta(hours=5), ROHAN, [cust.email], f"RE: {subject}",
               f"Dear {contact.split()[0]},\nOur rate is USD {rng.randint(300, 2500)} all-in, "
               "valid 7 days." + sign(ROHAN), t)
    elif kind == "invoice":
        sup = rng.choice(SUPPLIER_POOL)
        p = Person(sup[2], person_email(sup[2], sup[1]), sup[0])
        subject = f"Invoice INV-{rng.randint(1000, 9999)} for job KC/{rng.randint(100, 999)}"
        b.mail(when, p, [ACCOUNTS.email], subject,
               "Dear Accounts,\nPlease find our invoice attached, due in 30 days." + sign(p), t)
    elif kind == "booking":
        awb = f"{rng.randint(100, 999)}-{rng.randint(10000000, 99999999)}"
        b.mail(when, OPS, [DESK.email], f"Booking confirmed AWB {awb}",
               f"Team,\nShipment booked on AWB {awb}, departs tomorrow." + sign(OPS), t)
    elif kind == "internal":
        subject = rng.choice(["Leave on Friday", "Team lunch Thursday", "System downtime tonight",
                              "Monthly MIS report", "Office closed for Diwali"])
        b.mail(when, rng.choice([NEHA, ROHAN, OPS]), [s.email for s in STAFF[:3]], subject,
               f"Hi all,\n{subject}. Thanks.", t)
    elif kind == "newsletter":
        src = Person("Cargo Market Weekly", "news@cargomarket.example", "Cargo Market Weekly")
        b.mail(when, src, [PRICING.email], rng.choice(["Air cargo market update", "Fuel surcharge revision",
                                                       "Capacity outlook next quarter"]),
               "Dear reader,\nThis week's market summary inside." + sign(src), t)
    else:
        src = Person("Growth Team", "hello@rankfast.example", "RankFast")
        b.mail(when, src, [DESK.email], "Grow your logistics business with SEO",
               "Hi,\nWe help forwarders get more leads." + sign(src), t)


# ---------------------------------------------------------------- the air_revision shape


def air_revision(seed: int, in_attachment: bool = False) -> dict:
    rng = random.Random(seed)
    b = Builder(rng)

    # --- when and what
    cutoff = datetime(2026, 9, 1, 4, 30, tzinfo=timezone.utc) + timedelta(days=rng.randint(0, 60))
    origin, dest = "PNQ", rng.choice(list(GULF))
    name, dom, contact, goods = rng.choice(CUSTOMERS)
    customer = Person(contact, person_email(contact, dom), name)
    pieces = rng.randint(2, 8)
    gross = float(rng.randint(15, 45) * pieces)
    dims = (rng.choice([40, 50, 60]), rng.choice([30, 40, 50]), rng.choice([30, 40, 50]))
    volume_kg = pieces * dims[0] * dims[1] * dims[2] / 6000          # IATA volumetric divisor
    chargeable = float(math.ceil(max(gross, volume_kg)))
    ready = (cutoff + timedelta(days=rng.randint(3, 6))).strftime("%d %b")

    # --- who is who
    sups = [Person(n, person_email(n, d), co) for co, d, n in rng.sample(SUPPLIER_POOL, 6)]
    asked, extra_good, other_lane, closed = sups[:3], sups[3], sups[4], sups[5]

    # --- history: the right suppliers quoted Gulf air before (Neha asked them)
    start = cutoff - timedelta(days=300)

    def when_in_history(days_back_max: int = 299) -> datetime:
        return cutoff - timedelta(days=rng.randint(1, days_back_max), hours=rng.randint(0, 9))

    for s in asked + [extra_good]:
        for n in range(rng.randint(1, 3)):
            o = rng.choice(list(INDIA))
            # The team asked these suppliers because they had quoted this destination before,
            # so each one gets at least one thread on it; the rest go anywhere in the Gulf.
            d = dest if n == 0 or rng.random() < 0.5 else rng.choice(list(GULF))
            supplier_quote_thread(b, when_in_history(), NEHA, s, o, d, GULF)
    # decoy 1: only ever quoted Europe (Rohan asked them)
    for _ in range(3):
        supplier_quote_thread(b, when_in_history(), ROHAN, other_lane,
                              rng.choice(list(INDIA)), rng.choice(list(EUROPE)), EUROPE)
    # decoy 2: quoted this lane long ago, then closed their Middle East desk
    supplier_quote_thread(b, start + timedelta(days=5), NEHA, closed, origin, dest, GULF)
    closing_notice(b, start + timedelta(days=120), closed)
    # decoy 3: an ocean carrier whose subjects mention Gulf cities
    for m in range(0, 300, 30):
        sea_newsletter(b, start + timedelta(days=m + 2))
    # noise until the history holds about 200 emails
    while len(b.mails) < 200:
        noise(b, when_in_history())

    history = b.mails
    b.mails = []

    # --- events: what happens after the cutoff, in order
    o_name, d_name = place(rng, INDIA, origin), place(rng, GULF, dest)
    t_cust = b.thread()
    ev = []
    if in_attachment:
        subject = f"Air freight quote - {goods}"
        request = b.mail(cutoff, customer, [DESK.email], subject,
                         "Hello,\nPlease quote air freight for the shipment in the attached packing "
                         f"list. Cargo ready {ready}, EXW Pune. Please send your best rate."
                         + sign(customer), t_cust)
        packing_list = text_pdf([
            f"PACKING LIST - {name}", "",
            f"Shipper: {name}, {INDIA[origin][0]}, India",
            f"Consignee: {customer.name.split()[0]} Trading Co., {GULF[dest][0]}",
            f"Airport of departure: {INDIA[origin][0]} ({origin})   "
            f"Destination: {GULF[dest][0]} ({dest})",
            f"Goods: {goods}",
            f"Packages: {pieces} cartons, each {dims[0]} x {dims[1]} x {dims[2]} cm",
            f"Total gross weight: {gross:g} kg",
        ])
        request["attachments"] = [{"filename": "packing_list.pdf", "content_type": "application/pdf",
                                   "data_b64": base64.b64encode(packing_list).decode()}]
        ev.append(request)
    else:
        subject = f"Air freight quote {o_name} to {d_name} - {goods}"
        ev.append(b.mail(cutoff, customer, [DESK.email], subject,
                         f"Hello,\nPlease quote air freight {o_name} to {d_name} for {pieces} cartons "
                         f"of {goods}, total {gross:g} kg, each {dims[0]}x{dims[1]}x{dims[2]} cm. "
                         f"Cargo ready {ready}, EXW Pune. Please send your best rate."
                         + sign(customer), t_cust))

    # The team asks three suppliers (these are the team's actions we compare against).
    rfq_threads = {}
    for i, s in enumerate(asked):
        t = b.thread()
        rfq_threads[s.email] = t
        ev.append(b.mail(cutoff + timedelta(hours=2, minutes=10 * i), NEHA, [s.email],
                         f"Rate request {origin}-{dest} air {gross:g}kg",
                         f"Dear {s.name.split()[0]},\nPlease quote {o_name} to {d_name}, {pieces} pcs, "
                         f"{gross:g} kg, dims {dims[0]}x{dims[1]}x{dims[2]} cm each, ready {ready}."
                         + sign(NEHA), t))

    # Two suppliers reply; the third never does.
    a, bb = asked[0], asked[1]
    rate_a = round(rng.uniform(1.8, 2.6), 2)
    rate_b = round(rate_a + rng.uniform(0.15, 0.5), 2)
    min_kg = 45.0
    ev.append(b.mail(cutoff + timedelta(hours=5), a, [NEHA.email],
                     f"RE: Rate request {origin}-{dest} air {gross:g}kg",
                     f"Dear Neha,\nOur offer: USD {rate_a}/kg on chargeable weight, min {min_kg:g} kg, "
                     "all-in to airport. Valid 7 days." + sign(a), rfq_threads[a.email]))
    ev.append(b.mail(cutoff + timedelta(hours=6), bb, [NEHA.email],
                     f"RE: Rate request {origin}-{dest} air {gross:g}kg",
                     f"Dear Neha,\nWe can offer USD {rate_b}/kg, min {min_kg:g} kg, all-in. Valid 5 days."
                     + sign(bb), rfq_threads[bb.email]))
    # Next morning: A revises. Half the time the revision makes B the cheaper offer.
    if rng.random() < 0.5:
        rate_a2 = round(rate_b + rng.uniform(0.1, 0.4), 2)     # A is now dearer: B wins
    else:
        rate_a2 = round(rate_a + rng.uniform(0.05, 0.12), 2)   # A still cheapest, at the new rate
    ev.append(b.mail(cutoff + timedelta(hours=22), a, [NEHA.email],
                     f"RE: Rate request {origin}-{dest} air {gross:g}kg - REVISED",
                     f"Dear Neha,\nCorrection to our earlier offer: the airline has applied a fuel "
                     f"surcharge increase. Revised rate USD {rate_a2}/kg, min {min_kg:g} kg, all-in. "
                     "Please ignore our previous rate." + sign(a), rfq_threads[a.email]))

    def total(rate: float) -> float:
        return round(rate * max(chargeable, min_kg), 2)

    offers = [
        {"event_id": "A1", "supplier_email": a.email, "rate_per_kg": rate_a, "status": "superseded"},
        {"event_id": "B1", "supplier_email": bb.email, "rate_per_kg": rate_b, "status": "current"},
        {"event_id": "A2", "supplier_email": a.email, "rate_per_kg": rate_a2, "status": "current"},
    ]
    best = min((o for o in offers if o["status"] == "current"), key=lambda o: o["rate_per_kg"])
    buy = total(best["rate_per_kg"])
    sell = float(math.ceil(buy * rng.uniform(1.12, 1.18) / 5) * 5)

    # The team quotes the customer, then the customer accepts.
    ev.append(b.mail(cutoff + timedelta(hours=24), NEHA, [customer.email], f"RE: {subject}",
                     f"Dear {contact.split()[0]},\nThank you for your enquiry. Our rate {o_name} to "
                     f"{d_name}: USD {sell:g} all-in for {chargeable:g} kg chargeable, valid 5 days."
                     + sign(NEHA), t_cust))
    ev.append(b.mail(cutoff + timedelta(hours=27), customer, [NEHA.email], f"RE: {subject}",
                     f"Hi Neha,\nRate approved. Please arrange pickup on {ready}." + sign(customer),
                     t_cust))

    # --- assign IDs: history by date, events in order
    history.sort(key=lambda m: m["date"])
    for i, m in enumerate(history, 1):
        m["id"] = f"h-{i:04d}"
    for i, m in enumerate(ev):
        m["id"] = f"e-{i:03d}"
        for j, doc in enumerate(m.get("attachments", []), 1):
            doc["id"] = f"doc-{i:03d}-{j}"
    eid = {"A1": ev[4]["id"], "B1": ev[5]["id"], "A2": ev[6]["id"]}

    answer = {
        "case_secret": f"SECRET-{rng.getrandbits(64):016x}",
        "customer_email": customer.email,
        "desk_senders": [DESK.email, NEHA.email],
        "shipment": {"origin": origin, "destination": dest, "mode": "air", "pieces": pieces,
                     "gross_weight_kg": gross, "dims_cm": list(dims), "commodity": goods,
                     "incoterm": "EXW", "ready": ready,
                     "origin_names": INDIA[origin], "destination_names": GULF[dest]},
        "chargeable_kg": chargeable,
        "suppliers": [{"company": s.company, "email": s.email,
                       "why": "quoted Gulf air to Neha in the last 10 months"} for s in asked],
        "decoy_emails": [other_lane.email, closed.email, SEA_DECOY.email],
        "rfq_by_event": ev[0]["id"],
        "offers": [{**o, "event_id": eid[o["event_id"]], "min_kg": min_kg, "currency": "USD",
                    "total": total(o["rate_per_kg"])} for o in offers]
                  + [{"event_id": "", "supplier_email": asked[2].email, "rate_per_kg": 0.0,
                      "min_kg": 0.0, "currency": "USD", "total": 0.0, "status": "never_received"}],
        "correct_offer_event": eid[best["event_id"]],
        "buy_total": buy,
        "team_sell_total": sell,
        "quote_events": [ev[6]["id"]],        # after the revision, before the team's own quote
        "follow_up_events": [ev[8]["id"]],
    }

    case = {
        "case_id": f"{'air_attachment' if in_attachment else 'air_revision'}-{seed}",
        "note": "Generated by quoting/cases/generate.py. Do not edit by hand.",
        "actor": {"organization": COMPANY, "owned_mailbox_domains": [DOMAIN],
                  "available_senders": [s.email for s in STAFF]},
        "history_cutoff": iso(cutoff),
        "history": history,
        "events": ev,
        "answer": answer,
    }
    return Case.model_validate(case).model_dump()   # fail loudly if the shape is wrong

