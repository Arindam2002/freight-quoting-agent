"""Synthetic quote-request inbox.

Every thread is built from a known shipment, message by message, so the gold labels
(message classes, party roles, final facts, which message stated each fact, and what is
still missing) come out of the same code that wrote the emails. No language model is
used, which keeps the eval honest: the model that extracts never wrote the data.

    uv run python -m shared.datagen            # writes data/threads, data/gold, data/carriers.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, time
from pathlib import Path

from fpdf import FPDF

from shared.reference import ASIA_US, COMMODITIES, COMMODITIES_SV, NORTH_EUROPE, PLACES, ROAD_LANES
from shared.schema import (
    ContainerFact, FloatFact, HandlingFact, IncotermFact, IntFact, MessageLabel, ModeFact,
    PartyLabel, Shipment, StrFact, ThreadExtraction, empty_shipment, missing_for,
)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# --------------------------------------------------------------------------- people


@dataclass(frozen=True)
class Person:
    name: str
    email: str
    title: str
    company: str


FORWARDER = "Baltic Bridge Logistics"
MAILBOX = Person("Quotes desk", "quotes@balticbridge.example", "", FORWARDER)
SALES = Person("Emma Larsson", "emma.larsson@balticbridge.example", "Key Account Manager", FORWARDER)
PRICING = Person("Johan Berg", "johan.berg@balticbridge.example", "Pricing Desk", FORWARDER)

CUSTOMERS = [
    ("Nordvik Interiör AB", "nordvik.example", ["Anna Holm", "Per Ekström"], "SE"),
    ("Kestrel Outdoor Ltd", "kestrel-outdoor.example", ["Tom Wright", "Priya Shah"], "GB"),
    ("Hansa Werkzeug GmbH", "hansa-werkzeug.example", ["Lukas Brandt", "Mia Keller"], "DE"),
    ("Fjordline Seafood AS", "fjordline-seafood.example", ["Ingrid Dahl", "Ole Hansen"], "NO"),
    ("Saigon Textile Co.", "saigontextile.example", ["Nguyen Van An", "Tran Thi Mai"], "VN"),
    ("Pune Auto Components Pvt Ltd", "puneauto.example", ["Rahul Mehta", "Sneha Kulkarni"], "IN"),
    ("Lumen Lighting Oy", "lumen-lighting.example", ["Eero Virtanen", "Aino Laine"], "FI"),
    ("Brightwater Paints BV", "brightwater.example", ["Daan de Vries", "Sanne Bakker"], "NL"),
    ("Volt Cell Energy", "voltcell.example", ["Kim Ji-ho", "Park Min-seo"], "KR"),
    ("Harbor Home Goods Inc", "harborhome.example", ["Jessica Miller", "David Chen"], "US"),
    ("Göta Kakel AB", "gotakakel.example", ["Erik Sjöberg", "Linnea Berg"], "SE"),
    ("Pedal Works ApS", "pedalworks.example", ["Mads Nielsen", "Freja Jensen"], "DK"),
]
SWEDISH_CUSTOMERS = {"Nordvik Interiör AB", "Göta Kakel AB"}

CONSIGNEES = [
    ("Stockholm Retail Group", "sthlm-retail.example", "Karin Lund"),
    ("Hamburg Distribution KG", "hh-distribution.example", "Jonas Weber"),
    ("Oslo Seafood Import", "oslo-seafood.example", "Siri Moen"),
    ("Rotterdam Warehousing", "rtm-warehousing.example", "Pieter Smit"),
    ("Helsinki Home Oy", "helsinki-home.example", "Juha Koskinen"),
]


def _email(name: str, domain: str) -> str:
    first, *rest = name.lower().replace("ö", "o").replace("ä", "a").replace("å", "a").split()
    return f"{first}.{rest[-1] if rest else 'x'}@{domain}"


# --------------------------------------------------------------------------- shipment truth

MONTHS_SV = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti",
             "september", "oktober", "november", "december"]
NUM_WORDS = {1: "one", 2: "two", 3: "three", 4: "four"}
NUM_WORDS_SV = {1: "en", 2: "två", 3: "tre", 4: "fyra"}
CONTAINER_WORDS = {
    "20GP": ["20ft standard", "20' dry", "20' GP", "20ft dry container"],
    "40GP": ["40ft standard", "40' dry van", "40' GP"],
    "40HC": ["40ft high cube", "40' HC", "40HQ", "40-foot high cube"],
    "20RF": ["20ft reefer", "20' reefer container"],
    "40RF": ["40ft reefer", "40' reefer", "40-foot reefer"],
}
INCOTERMS_BY_MODE = {
    "sea_fcl": ["FOB", "FOB", "EXW", "CIF", "CFR", "FCA", "DAP"],
    "sea_lcl": ["FOB", "EXW", "FCA", "CIF", "DAP"],
    "air": ["EXW", "FCA", "FCA", "CPT", "DAP"],
    "road": ["EXW", "FCA", "DAP", "DAP", "DDP"],
}


def _weekday_after(start: date, days: int) -> date:
    d = start + timedelta(days=days)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def sample_shipment(rng: random.Random, start: date) -> dict:
    commodity, handling = rng.choice(COMMODITIES)
    if handling == "oversized":
        mode = "road"
    elif handling == "reefer":
        mode = rng.choice(["sea_fcl", "sea_fcl", "air"])
    else:
        mode = rng.choices(["sea_fcl", "sea_lcl", "air", "road"], weights=[45, 20, 20, 15])[0]

    if mode == "road":
        origin, destination = rng.choice(ROAD_LANES)
    else:
        a, b = rng.choice(ASIA_US), rng.choice(NORTH_EUROPE)
        origin, destination = (a, b) if rng.random() < 0.8 else (b, a)

    s: dict = {
        "origin": origin, "destination": destination, "mode": mode,
        "incoterm": rng.choice(INCOTERMS_BY_MODE[mode]), "commodity": commodity,
        "special_handling": [handling] if handling else [],
        "container_type": None, "container_count": None, "volume_cbm": None,
        "ready_date": _weekday_after(start, rng.randint(6, 24)).isoformat(),
    }
    if mode == "sea_fcl":
        ctype = rng.choice(["20RF", "40RF"]) if handling == "reefer" else rng.choice(["20GP", "40GP", "40HC", "40HC"])
        count = rng.choice([1, 1, 2, 2, 3, 4])
        per_box = rng.randint(6000, 17000 if ctype.startswith("20") else 21000)
        s.update(container_type=ctype, container_count=count, gross_weight_kg=float(round(per_box * count, -1)))
        if rng.random() < 0.5:
            per_cbm = {"20GP": 27, "20RF": 25, "40GP": 58, "40HC": 68, "40RF": 59}[ctype]
            s["volume_cbm"] = round(per_cbm * count * rng.uniform(0.75, 0.98), 1)
    elif mode == "sea_lcl":
        s.update(gross_weight_kg=float(round(rng.randint(300, 6000), -1)), volume_cbm=round(rng.uniform(1.5, 15), 1))
    elif mode == "air":
        s.update(gross_weight_kg=float(rng.randint(80, 2500)), volume_cbm=round(rng.uniform(0.4, 12), 2))
    else:
        s.update(gross_weight_kg=float(round(rng.randint(1500, 22000), -1)), volume_cbm=round(rng.uniform(6, 80), 1))
    return s


# --------------------------------------------------------------------------- phrasing


@dataclass
class Ctx:
    rng: random.Random
    swedish: bool
    msg_date: date


def place(ctx: Ctx, code: str) -> str:
    return ctx.rng.choice(PLACES[code])


def say_lane(ctx: Ctx, s: dict) -> str:
    o, d = place(ctx, s["origin"]), place(ctx, s["destination"])
    if ctx.swedish:
        return ctx.rng.choice([f"från {o} till {d}", f"{o} – {d}"])
    if s["mode"] == "road":
        return ctx.rng.choice([f"pickup in {o}, delivery to {d}", f"from {o} to {d}"])
    if s["mode"].startswith("sea"):
        return ctx.rng.choice([f"from {o} to {d}", f"POL {o} / POD {d}", f"{o} -> {d}"])
    return ctx.rng.choice([f"from {o} to {d}", f"{o} to {d} airport"])


def say_mode(ctx: Ctx, mode: str) -> str:
    if ctx.swedish:
        return {"sea_fcl": "sjöfrakt, fulla containrar", "sea_lcl": "sjöfrakt, styckegods (LCL)",
                "air": "flygfrakt", "road": "lastbil"}[mode]
    return ctx.rng.choice({
        "sea_fcl": ["sea freight, FCL", "full container load by sea", "ocean FCL"],
        "sea_lcl": ["LCL sea freight", "sea freight as consolidation (LCL)", "LCL"],
        "air": ["air freight", "by air", "airfreight"],
        "road": ["by road", "by truck", "road freight (FTL)"],
    }[mode])


def say_incoterm(ctx: Ctx, s: dict, value: str) -> str:
    named = place(ctx, s["origin"] if value in ("FOB", "FCA", "FAS", "EXW") else s["destination"])
    if ctx.swedish:
        return f"Leveransvillkor: {value} {named}"
    if value == "EXW":
        return ctx.rng.choice(["Terms are EXW our warehouse.", "EXW, pickup at the factory."])
    return ctx.rng.choice([f"Terms: {value} {named}.", f"We buy {value} {named}.", f"Incoterm is {value}."])


def say_commodity(ctx: Ctx, value: str) -> str:
    if ctx.swedish:
        return f"Varan är {COMMODITIES_SV[value]}."
    return ctx.rng.choice([f"Commodity: {value}.", f"The goods are {value}.", f"It's {value}, packed in cartons on pallets."])


def say_weight(ctx: Ctx, kg: float) -> str:
    if ctx.swedish:
        return f"Bruttovikt {kg:,.0f} kg".replace(",", " ") + "."
    form = ctx.rng.random()
    if form < 0.1:
        return f"Gross weight about {round(kg / 0.45359237):,} lbs."
    if form < 0.3 and kg >= 1000:
        return f"Total weight {kg / 1000:.2f} tonnes gross."
    return ctx.rng.choice([f"Gross weight: {kg:,.0f} kg.", f"GW {kg:,.0f} KGS.", f"Approx. {kg:.0f} kg gross."])


def say_volume(ctx: Ctx, cbm: float) -> str:
    if ctx.swedish:
        return f"Volym ca {cbm} kbm.".replace(".", ",", 1) if ctx.rng.random() < 0.5 else f"Volym {cbm} m3."
    return ctx.rng.choice([f"Volume {cbm} cbm.", f"{cbm} m3 in total.", f"Measurement: {cbm} CBM."])


def say_containers(ctx: Ctx, ctype: str, count: int) -> str:
    if ctx.swedish:
        return f"{NUM_WORDS_SV[count]} st {ctype}"
    word = ctx.rng.choice(CONTAINER_WORDS[ctype])
    return ctx.rng.choice([f"{count} x {ctype}", f"{count}x{word}", f"{NUM_WORDS[count]} {word}"])


def say_ready(ctx: Ctx, target: date) -> tuple[str, date]:
    """Returns the phrase and the date it actually means (relative phrases move the date)."""
    r = ctx.rng.random()
    if ctx.swedish:
        return f"Godset är klart {target.day} {MONTHS_SV[target.month - 1]}.", target
    if r < 0.25:
        friday = ctx.msg_date + timedelta(days=(4 - ctx.msg_date.weekday()) % 7 + 7)
        return "Cargo will be ready Friday next week.", friday
    if r < 0.45:
        return f"Ready date {target.isoformat()}.", target
    if r < 0.7:
        return f"Cargo ready {target.strftime('%d %b')}.", target
    day = target.day
    suffix = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"Goods ready for pickup on {target.strftime('%B')} {day}{suffix}.", target


def say_handling(ctx: Ctx, flag: str) -> str:
    if ctx.swedish:
        return {"dangerous_goods": "Obs: farligt gods, klass 9 (UN3480).",
                "reefer": "Kräver kyla, -18°C.", "oversized": "Överbredd last, 3,2 m bred."}[flag]
    return ctx.rng.choice({
        "dangerous_goods": ["Note this is DG cargo, UN3480 class 9.", "Dangerous goods: class 3, UN1263."],
        "reefer": ["Needs temperature control at -18°C.", "Reefer required, set point +2°C."],
        "oversized": ["It's an oversized load, 3.2 m wide.", "Out-of-gauge piece, needs a special trailer."],
    }[flag])


# --------------------------------------------------------------------------- messages


@dataclass
class Msg:
    id: str
    sender: Person
    to: list[Person]
    cc: list[Person]
    when: datetime
    subject: str
    body: str
    cls: str
    attachments: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        p = lambda x: {"name": x.name, "email": x.email}  # noqa: E731
        return {
            "id": self.id, "from": p(self.sender), "to": [p(x) for x in self.to], "cc": [p(x) for x in self.cc],
            "date": self.when.isoformat(timespec="minutes"), "subject": self.subject, "body": self.body,
            "attachments": self.attachments,
        }


def signature(p: Person, swedish: bool) -> str:
    sign_off = "Med vänliga hälsningar" if swedish else random.choice(["Best regards", "Kind regards", "Thanks"])
    return f"{sign_off},\n{p.name}\n{p.title}\n{p.company}"


def quote_block(prev: Msg) -> str:
    quoted = "\n".join("> " + line for line in prev.body.splitlines())
    return f"\n\nOn {prev.when:%a, %d %b %Y at %H:%M}, {prev.sender.name} <{prev.sender.email}> wrote:\n{quoted}"


def as_table(rows: list[tuple[str, str]]) -> str:
    width = max(len(k) for k, _ in rows) + 2
    lines = [f"{'Item'.ljust(width)}| Details", "-" * (width + 20)]
    lines += [f"{k.ljust(width)}| {v}" for k, v in rows]
    return "\n".join(lines)


def packing_list_pdf(path: Path, shipper: str, consignee: str, commodity: str, kg: float, cbm: float | None,
                     rng: random.Random) -> None:
    lines = rng.randint(2, 4)
    shares = [rng.uniform(1, 3) for _ in range(lines)]
    total = sum(shares)
    kgs = [round(kg * s / total, 2) for s in shares]
    kgs[-1] = round(kg - sum(kgs[:-1]), 2)
    cbms = None
    if cbm is not None:
        cbms = [round(cbm * s / total, 2) for s in shares]
        cbms[-1] = round(cbm - sum(cbms[:-1]), 2)
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "PACKING LIST", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=10)
    pdf.cell(0, 6, f"Shipper: {shipper}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Consignee: {consignee}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Description of goods: {commodity}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 10)
    for head, w in (("Line", 15), ("Cartons", 25), ("Gross weight (kg)", 45), ("Volume (cbm)", 35)):
        pdf.cell(w, 7, head, border=1)
    pdf.ln()
    pdf.set_font("Helvetica", size=10)
    for i in range(lines):
        pdf.cell(15, 7, str(i + 1), border=1)
        pdf.cell(25, 7, str(rng.randint(20, 400)), border=1)
        pdf.cell(45, 7, f"{kgs[i]:,.2f}", border=1)
        pdf.cell(35, 7, f"{cbms[i]:.2f}" if cbms else "-", border=1)
        pdf.ln()
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 10)
    tail = f"   TOTAL VOLUME: {cbm:.2f} CBM" if cbm is not None else ""
    pdf.cell(0, 7, f"TOTAL GROSS WEIGHT: {kg:,.2f} KGS{tail}", new_x="LMARGIN", new_y="NEXT")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))


# --------------------------------------------------------------------------- thread builder

WITHHOLDABLE = ["incoterm", "gross_weight_kg", "volume_cbm", "ready_date", "container_count", "commodity"]


@dataclass
class Scenario:
    swedish: bool = False
    forward: bool = False
    split: bool = False
    question: bool = False
    change: bool = False
    missing: bool = False
    pdf: bool = False
    table: bool = False
    cc_consignee: bool = False
    cc_colleague: bool = False
    auto_reply: bool = False


def plan_scenarios(n: int, rng: random.Random) -> list[Scenario | str]:
    """A fixed mix so every kind of mess appears, then shuffled."""
    others = ["tracking", "invoice", "vendor"]
    quote_n = n - len(others)
    out: list[Scenario | str] = list(others)
    for i in range(quote_n):
        sc = Scenario(
            swedish=i < 2,
            forward=rng.random() < 0.25,
            split=rng.random() < 0.4,
            question=rng.random() < 0.25,
            change=rng.random() < 0.3,
            missing=rng.random() < 0.3,
            pdf=rng.random() < 0.25,
            table=rng.random() < 0.2,
            cc_consignee=rng.random() < 0.35,
            cc_colleague=rng.random() < 0.25,
            auto_reply=rng.random() < 0.12,
        )
        if sc.swedish:
            sc.forward = sc.pdf = sc.table = False
        out.append(sc)
    rng.shuffle(out)
    return out


class Builder:
    def __init__(self, tid: str, rng: random.Random, start: datetime):
        self.tid, self.rng, self.now = tid, rng, start
        self.msgs: list[Msg] = []
        self.parties: dict[str, str] = {MAILBOX.email: "forwarder_staff"}

    def next_time(self, hours: tuple[int, int] = (1, 30)) -> datetime:
        self.now += timedelta(hours=self.rng.randint(*hours), minutes=self.rng.randint(0, 59))
        if self.now.weekday() >= 5:
            self.now += timedelta(days=7 - self.now.weekday())
        if not 8 <= self.now.hour <= 17:
            self.now = datetime.combine(self.now.date() + timedelta(days=1), time(8, self.rng.randint(0, 59)))
        return self.now

    def add(self, sender: Person, to: list[Person], cc: list[Person], subject: str, body: str, cls: str,
            role_of: dict[str, str], when: datetime | None = None, attachments: list[dict] | None = None) -> Msg:
        m = Msg(f"{self.tid}-M{len(self.msgs) + 1}", sender, to, cc, when or self.next_time(), subject, body, cls,
                attachments or [])
        self.msgs.append(m)
        for p in [sender, *to, *cc]:
            self.parties.setdefault(p.email, role_of.get(p.email, "other"))
        return m


def build_quote_thread(tid: str, sc: Scenario, rng: random.Random) -> tuple[dict, ThreadExtraction]:
    start = datetime(2027, 1, 4, 9, 0) + timedelta(days=rng.randint(0, 40), hours=rng.randint(0, 7))
    if start.weekday() >= 5:
        start += timedelta(days=7 - start.weekday())
    truth = sample_shipment(rng, start.date())

    pool = [c for c in CUSTOMERS if (c[0] in SWEDISH_CUSTOMERS) == sc.swedish]
    company, domain, names, _ = rng.choice(pool)
    contact = Person(names[0], _email(names[0], domain), rng.choice(["Logistics Manager", "Purchasing", "Shipping Coordinator"]), company)
    colleague = Person(names[1], _email(names[1], domain), "Supply Chain", company)
    cons_company, cons_domain, cons_name = rng.choice(CONSIGNEES)
    consignee = Person(cons_name, _email(cons_name, cons_domain), "Inbound Logistics", cons_company)

    role_of = {contact.email: "customer", colleague.email: "customer", consignee.email: "consignee",
               SALES.email: "forwarder_staff", PRICING.email: "forwarder_staff", MAILBOX.email: "forwarder_staff"}
    b = Builder(tid, rng, start)
    sources: dict[str, str] = {}
    stated: dict = {}

    required = [f for f in ("incoterm", "gross_weight_kg", "volume_cbm", "ready_date", "container_count", "commodity")
                if truth.get(f) is not None]
    withheld: list[str] = []
    if sc.split or sc.question:
        withheld = rng.sample(required, k=min(len(required), rng.randint(1, 3)))
    never: list[str] = []
    if sc.missing:
        candidates = [f for f in required if f != "commodity"] or required
        never = rng.sample(candidates, k=1 if rng.random() < 0.7 else min(2, len(candidates)))
        withheld = [f for f in withheld if f not in never]
    if sc.pdf and "gross_weight_kg" in never:
        sc.pdf = False

    def sentences(fields: list[str], ctx: Ctx, msg_id: str) -> list[tuple[str, str, str]]:
        """(field key for the table, label, sentence) for each field stated in this message."""
        out = []
        for f in fields:
            if f == "lane":
                out.append(("lane", "Route", say_lane(ctx, truth)))
                sources["origin"] = sources["destination"] = msg_id
                stated["origin"], stated["destination"] = truth["origin"], truth["destination"]
            elif f == "mode":
                out.append(("mode", "Mode", say_mode(ctx, truth["mode"])))
                sources["mode"] = msg_id
                stated["mode"] = truth["mode"]
            elif f == "container_count":
                out.append(("containers", "Equipment", say_containers(ctx, truth["container_type"], truth["container_count"])))
                sources["container_count"] = sources["container_type"] = msg_id
                stated["container_count"], stated["container_type"] = truth["container_count"], truth["container_type"]
            elif f == "incoterm":
                out.append((f, "Incoterm", say_incoterm(ctx, truth, truth["incoterm"])))
            elif f == "commodity":
                out.append((f, "Commodity", say_commodity(ctx, truth["commodity"])))
            elif f == "gross_weight_kg":
                out.append((f, "Gross weight", say_weight(ctx, truth["gross_weight_kg"])))
            elif f == "volume_cbm":
                out.append((f, "Volume", say_volume(ctx, truth["volume_cbm"])))
            elif f == "ready_date":
                text, actual = say_ready(ctx, date.fromisoformat(truth["ready_date"]))
                truth["ready_date"] = actual.isoformat()
                out.append((f, "Cargo ready", text))
            elif f == "special_handling":
                out.append((f, "Special handling", say_handling(ctx, truth["special_handling"][0])))
            if f not in ("lane", "mode", "container_count"):
                sources[f] = msg_id
                stated[f] = truth[f]
        return out

    # ---- message 1: the request (possibly forwarded internally)
    first_fields = ["lane", "mode"] + [f for f in required if f not in withheld and f not in never]
    if truth["special_handling"]:
        first_fields.append("special_handling")
    pdf_fields: list[str] = []
    if sc.pdf and "gross_weight_kg" in first_fields:
        pdf_fields = [f for f in ("gross_weight_kg", "volume_cbm") if f in first_fields]
        first_fields = [f for f in first_fields if f not in pdf_fields]

    implied_mode = truth["mode"] == "sea_fcl" and "container_count" in first_fields and rng.random() < 0.3
    if implied_mode:
        first_fields.remove("mode")

    when1 = b.next_time((0, 2))
    ctx = Ctx(rng, sc.swedish, when1.date())
    msg_id = f"{tid}-M1"
    parts = sentences(first_fields, ctx, msg_id)
    if implied_mode:
        sources["mode"] = msg_id
        stated["mode"] = "sea_fcl"
    lane_short = f"{PLACES[truth['origin']][0]} - {PLACES[truth['destination']][0]}"
    subject = (f"Offertförfrågan {lane_short}" if sc.swedish
               else rng.choice([f"Quote request {lane_short}", f"RFQ: {lane_short}", f"Rate needed {lane_short}"]))

    if sc.swedish:
        intro = "Hej,\n\nVi behöver en offert på en transport " + parts[0][2] + "."
        detail = "\n".join(p[2] if p[2].endswith(".") else p[2] + "." for p in parts[1:])
    else:
        intro = rng.choice(["Hi,", "Hello,", "Good morning,", "Dear team,"]) + "\n\n" + rng.choice([
            "Could you please send us a quote for a shipment ", "We need a rate for a shipment ",
            "Please quote the following, ",
        ]) + parts[0][2] + "."
        if sc.table:
            detail = as_table([(label, s.rstrip(".")) for _, label, s in parts[1:]])
        else:
            detail = "\n".join(("- " if rng.random() < 0.5 else "") + (s if s.endswith(".") else s + ".") for *_, s in parts[1:])
    attachments = []
    if pdf_fields:
        path = DATA / "attachments" / f"{tid}_packing_list.pdf"
        packing_list_pdf(path, company, consignee.company, truth["commodity"], truth["gross_weight_kg"],
                         truth["volume_cbm"] if "volume_cbm" in pdf_fields else None, rng)
        attachments = [{"filename": "packing_list.pdf", "path": f"attachments/{tid}_packing_list.pdf"}]
        detail += "\n\n" + ("Weights and measurements are in the attached packing list." if not sc.swedish
                            else "Vikt och volym finns i bifogad packlista.")
        for f in pdf_fields:
            sources[f] = msg_id
            stated[f] = truth[f]
    body1 = f"{intro}\n\n{detail}\n\n{signature(contact, sc.swedish)}"
    cc1 = ([consignee] if sc.cc_consignee else []) + ([colleague] if sc.cc_colleague else [])

    if sc.forward:
        original = Msg("orig", contact, [SALES], cc1, when1, subject, body1, "new_request", attachments)
        fwd_body = (rng.choice(["Hi Johan,", "Johan,", "Hi pricing,"]) + "\n\n" +
                    rng.choice(["Can you price this one? Good customer, they want an answer today.",
                                "Please quote, see below.", "New enquiry from a key account, see below."]) +
                    f"\n\n/{SALES.name.split()[0]}\n\n---------- Forwarded message ----------\n"
                    f"From: {contact.name} <{contact.email}>\nDate: {when1:%a, %d %b %Y %H:%M}\n"
                    f"Subject: {subject}\nTo: {SALES.email}\n"
                    + (f"Cc: {', '.join(p.email for p in cc1)}\n" if cc1 else "") + f"\n{body1}")
        for p in [contact, *cc1]:
            b.parties.setdefault(p.email, role_of[p.email])
        last = b.add(SALES, [MAILBOX], [], "FW: " + subject, fwd_body, "forwarder_reply", role_of,
                     when=b.next_time((0, 3)), attachments=attachments)
        # The forward carries the facts: re-point sources at it.
        for k, v in list(sources.items()):
            if v == msg_id:
                sources[k] = last.id
        replier_to, asker = [contact], PRICING
    else:
        last = b.add(contact, [MAILBOX], cc1, subject, body1, "new_request", role_of, when=when1, attachments=attachments)
        replier_to, asker = [contact], PRICING

    if sc.auto_reply:
        ooo = Person(colleague.name, colleague.email, colleague.title, company) if not sc.forward else SALES
        txt = ("Jag är på semester till och med nästa vecka och har begränsad tillgång till e-post."
               if sc.swedish else "I am out of the office until next Monday with limited access to email. "
                                  "For urgent matters please contact the team.")
        b.add(ooo, [MAILBOX], [], "Automatic reply: " + subject, txt, "other", role_of, when=b.next_time((0, 1)))

    # ---- forwarder asks for missing details, customer answers
    re_subject = ("SV: " if sc.swedish else "RE: ") + subject
    remaining = list(withheld)
    if sc.question and remaining:
        asked = remaining[: rng.randint(1, len(remaining))]
        labels = {"incoterm": "the Incoterm", "gross_weight_kg": "the gross weight", "volume_cbm": "the volume",
                  "ready_date": "when the cargo is ready", "container_count": "how many containers",
                  "commodity": "what the goods are"}
        q = (f"Hi {contact.name.split()[0]},\n\nThanks for the enquiry. Before I can ask the carriers, could you confirm "
             + " and ".join(labels[a] for a in asked) + f"?\n\n{signature(asker, False)}")
        last = b.add(asker, replier_to, [], re_subject, q + quote_block(last), "forwarder_reply", role_of)
        when = b.next_time()
        ctx = Ctx(rng, sc.swedish, when.date())
        nxt = f"{tid}-M{len(b.msgs) + 1}"
        ans = sentences(asked, ctx, nxt)
        greet = "Hej Johan,\n\n" if sc.swedish else rng.choice(["Hi Johan,\n\n", "Hello,\n\nSure. "])
        body = greet + "\n".join(s for *_, s in ans) + "\n\n" + signature(contact, sc.swedish)
        last = b.add(contact, [PRICING], [], re_subject, body + quote_block(last), "more_info", role_of, when=when)
        remaining = [f for f in remaining if f not in asked]

    if remaining and (sc.split or sc.question):
        ctx = Ctx(rng, sc.swedish, b.next_time((0, 20)).date())
        nxt = f"{tid}-M{len(b.msgs) + 1}"
        more = sentences(remaining, ctx, nxt)
        greet = ("Hej igen,\n\nGlömde att nämna:\n" if sc.swedish
                 else rng.choice(["Hi again,\n\nForgot to mention: ", "Hello,\n\nSome more details:\n", "Adding to my mail below: "]))
        body = greet + "\n".join(s for *_, s in more) + "\n\n" + signature(contact, sc.swedish)
        to = [PRICING] if sc.question else [MAILBOX]
        last = b.add(contact, to, [], re_subject, body + quote_block(last), "more_info", role_of, when=b.now)

    # ---- change of mind
    if sc.change:
        options = []
        if truth["mode"] == "sea_fcl" and "container_count" in stated:
            options.append("containers")
        if "ready_date" in stated:
            options.append("ready_date")
        if "gross_weight_kg" in stated and not sc.pdf:
            options.append("weight")
        if options:
            what = rng.choice(options)
            ctx = Ctx(rng, sc.swedish, b.next_time((2, 30)).date())
            nxt = f"{tid}-M{len(b.msgs) + 1}"
            if what == "containers":
                new_count = truth["container_count"] + rng.choice([1, 1, -1]) if truth["container_count"] > 1 else 2
                new_type = truth["container_type"]
                if not new_type.endswith("RF") and rng.random() < 0.4:
                    new_type = rng.choice([t for t in ("20GP", "40GP", "40HC") if t != new_type])
                truth["container_count"], truth["container_type"] = new_count, new_type
                text = ("Ändring: vi behöver " + say_containers(ctx, new_type, new_count) + " i stället." if sc.swedish
                        else rng.choice([f"Change of plan: make that {say_containers(ctx, new_type, new_count)} instead.",
                                         f"Update: we now need {say_containers(ctx, new_type, new_count)}, not what I wrote before."]))
                for f in ("container_count", "container_type"):
                    sources[f], stated[f] = nxt, truth[f]
            elif what == "ready_date":
                moved = _weekday_after(date.fromisoformat(truth["ready_date"]), rng.randint(3, 10))
                truth["ready_date"] = moved.isoformat()
                text = (f"Ändring: godset blir klart först {moved.day} {MONTHS_SV[moved.month - 1]}." if sc.swedish
                        else f"The supplier is late, so the ready date moves to {moved.strftime('%d %B')}.")
                sources["ready_date"], stated["ready_date"] = nxt, truth["ready_date"]
            else:
                new_w = float(round(truth["gross_weight_kg"] * rng.uniform(1.1, 1.4), -1))
                truth["gross_weight_kg"] = new_w
                text = (f"Rättelse: bruttovikten är {new_w:,.0f} kg.".replace(",", " ") if sc.swedish
                        else f"Correction, the gross weight is {new_w:,.0f} kg, not what I said earlier.")
                sources["gross_weight_kg"], stated["gross_weight_kg"] = nxt, new_w
            greet = "Hej,\n\n" if sc.swedish else rng.choice(["Hi,\n\n", "Hello again,\n\n"])
            body = greet + text + "\n\n" + signature(contact, sc.swedish)
            last = b.add(contact, [PRICING if sc.question else MAILBOX], [], re_subject, body + quote_block(last),
                         "change", role_of, when=b.now)

    # ---- gold
    def fact(cls, key):
        v = stated.get(key)
        return cls(value=v, source_message_id=sources.get(key) if v is not None else None)

    shipment = Shipment(
        origin=fact(StrFact, "origin"), destination=fact(StrFact, "destination"), mode=fact(ModeFact, "mode"),
        incoterm=fact(IncotermFact, "incoterm"), commodity=fact(StrFact, "commodity"),
        gross_weight_kg=fact(FloatFact, "gross_weight_kg"), volume_cbm=fact(FloatFact, "volume_cbm"),
        container_type=fact(ContainerFact, "container_type"), container_count=fact(IntFact, "container_count"),
        ready_date=fact(StrFact, "ready_date"),
        special_handling=HandlingFact(value=stated.get("special_handling", []),
                                      source_message_id=sources.get("special_handling")),
    )
    gold = ThreadExtraction(
        is_quote_request=True,
        messages=[MessageLabel(message_id=m.id, message_class=m.cls) for m in b.msgs],
        parties=[PartyLabel(email=e, role=r) for e, r in b.parties.items()],
        shipment=shipment,
        missing_fields=missing_for(shipment),
    )
    thread = {"thread_id": tid, "mailbox": MAILBOX.email, "messages": [m.to_json() for m in b.msgs],
              "_scenario": {k: v for k, v in vars(sc).items() if v} | {"never_given": never}}
    return thread, gold


def build_other_thread(tid: str, kind: str, rng: random.Random) -> tuple[dict, ThreadExtraction]:
    start = datetime(2027, 1, 4, 9, 0) + timedelta(days=rng.randint(0, 40))
    company, domain, names, _ = rng.choice(CUSTOMERS)
    contact = Person(names[0], _email(names[0], domain), "Logistics", company)
    role_of = {contact.email: "customer", PRICING.email: "forwarder_staff", MAILBOX.email: "forwarder_staff"}
    b = Builder(tid, rng, start)
    if kind == "tracking":
        box = f"MSKU{rng.randint(1000000, 9999999)}"
        first = b.add(contact, [MAILBOX], [], f"Where is container {box}?",
                      f"Hi,\n\nCould you give us an update on {box}? It was due in Gothenburg on Monday and we "
                      f"have a truck booked.\n\n{signature(contact, False)}", "other", role_of)
        b.add(PRICING, [contact], [], f"RE: Where is container {box}?",
              f"Hi {contact.name.split()[0]},\n\nThe vessel was delayed by weather in Rotterdam; new ETA is Thursday. "
              f"I'll let you know once it's discharged.\n\n{signature(PRICING, False)}" + quote_block(first),
              "forwarder_reply", role_of)
    elif kind == "invoice":
        inv = f"BBL-{rng.randint(10000, 99999)}"
        b.add(contact, [MAILBOX], [], f"Invoice {inv} – wrong amount",
              f"Hello,\n\nInvoice {inv} charges terminal handling twice. Please send a credit note for the "
              f"difference.\n\n{signature(contact, False)}", "other", role_of)
    else:
        vendor = Person("Max Fischer", "max@routeoptimiser.example", "Sales", "RouteOptimiser")
        b.add(vendor, [MAILBOX], [], "Cut your freight admin by 40%",
              "Hi there,\n\nForwarders using RouteOptimiser save hours every week. Book a 15-minute demo this "
              "week and get the first month free.\n\nMax", "other", role_of)
    gold = ThreadExtraction(
        is_quote_request=False,
        messages=[MessageLabel(message_id=m.id, message_class=m.cls) for m in b.msgs],
        parties=[PartyLabel(email=e, role=r) for e, r in b.parties.items()],
        shipment=empty_shipment(), missing_fields=[],
    )
    thread = {"thread_id": tid, "mailbox": MAILBOX.email, "messages": [m.to_json() for m in b.msgs],
              "_scenario": {"other": kind}}
    return thread, gold


# --------------------------------------------------------------------------- carriers


def build_carriers(rng: random.Random, n: int = 200) -> list[dict]:
    first = ["Nordic", "Atlas", "Blue", "Orient", "Polar", "Harbor", "Swift", "Vega", "Delta", "Iron", "Silver",
             "Global", "Coastal", "Eastern", "Westwind", "Summit", "Crown", "Anchor", "Pacific", "Baltic"]
    second = ["Line", "Shipping", "Cargo", "Freight", "Express", "Logistics", "Haulage", "Air Cargo", "Lines", "Transport"]
    regions = ["ASIA>EU", "EU>ASIA", "US>EU", "EU>US", "INDIA>EU", "EU>EU"]
    out = []
    used = set()
    while len(out) < n:
        name = f"{rng.choice(first)} {rng.choice(second)}"
        if name in used:
            name += f" {rng.randint(2, 9)}"
        if name in used:
            continue
        used.add(name)
        if "Air" in name:
            modes = ["air"]
        elif "Haulage" in name or "Transport" in name:
            modes = ["road"]
        else:
            modes = rng.sample(["sea_fcl", "sea_lcl", "air", "road"], k=rng.randint(1, 3))
        lanes = ["EU>EU"] if modes == ["road"] else rng.sample(regions[:5], k=rng.randint(1, 4))
        if "road" in modes and "EU>EU" not in lanes:
            lanes.append("EU>EU")
        out.append({
            "carrier_id": f"C{len(out) + 1:03d}", "name": name, "modes": "|".join(sorted(modes)),
            "lanes": "|".join(sorted(lanes)), "reply_rate": round(rng.uniform(0.15, 0.95), 2),
            "price_index": round(rng.uniform(0.8, 1.4), 2), "handles_dg": rng.random() < 0.35,
            "handles_reefer": rng.random() < 0.3, "handles_oversized": rng.random() < 0.2,
        })
    return out


# --------------------------------------------------------------------------- main


def generate(n: int = 40, seed: int = 7, out: Path = DATA) -> None:
    rng = random.Random(seed)
    random.seed(seed)  # signature() uses the module RNG
    (out / "threads").mkdir(parents=True, exist_ok=True)
    (out / "gold").mkdir(parents=True, exist_ok=True)
    for old in list((out / "threads").glob("G*.json")) + list((out / "gold").glob("G*.json")):
        old.unlink()
    for i, sc in enumerate(plan_scenarios(n, rng), start=1):
        tid = f"G{i:03d}"
        trng = random.Random(seed * 1000 + i)
        thread, gold = (build_other_thread(tid, sc, trng) if isinstance(sc, str) else build_quote_thread(tid, sc, trng))
        (out / "threads" / f"{tid}.json").write_text(json.dumps(thread, indent=2, ensure_ascii=False))
        (out / "gold" / f"{tid}.json").write_text(gold.model_dump_json(indent=2))
    carriers = build_carriers(random.Random(seed + 1))
    with open(out / "carriers.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(carriers[0]))
        w.writeheader()
        w.writerows(carriers)
    print(f"Wrote {n} threads to {out / 'threads'}, gold labels to {out / 'gold'}, {len(carriers)} carriers.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    generate(args.n, args.seed)
