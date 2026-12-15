"""The shared vocabulary: message classes, party roles, the shipment schema and the
extraction result. The data generator writes gold labels in exactly this shape and
every system (baseline, agent) returns it, so scoring compares like with like."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

MessageClass = Literal[
    "new_request",      # a shipper asks for a quote
    "more_info",        # adds or confirms details for a request already made
    "change",           # changes a detail stated earlier in the thread
    "forwarder_reply",  # written by the forwarder's own staff (question, forward, note)
    "other",            # not about a quote: tracking, invoices, auto-replies
]
MESSAGE_CLASSES: tuple[str, ...] = MessageClass.__args__  # type: ignore[attr-defined]

PartyRole = Literal[
    "customer",         # anyone at the company asking for the quote
    "consignee",        # anyone at the company receiving the goods, when not the customer
    "forwarder_staff",  # the forwarder's own people and shared mailboxes
    "other",            # anyone else copied in
]

Mode = Literal["sea_fcl", "sea_lcl", "air", "road"]
Incoterm = Literal["EXW", "FCA", "FAS", "FOB", "CFR", "CIF", "CPT", "CIP", "DAP", "DPU", "DDP"]
ContainerType = Literal["20GP", "40GP", "40HC", "20RF", "40RF"]
SpecialHandling = Literal["dangerous_goods", "reefer", "oversized"]

FieldName = Literal[
    "origin", "destination", "mode", "incoterm", "commodity", "gross_weight_kg",
    "volume_cbm", "container_type", "container_count", "ready_date", "special_handling",
]
FIELDS: tuple[str, ...] = FieldName.__args__  # type: ignore[attr-defined]

# What a forwarder needs before it can ask carriers for a rate.
_COMMON_REQUIRED = ("origin", "destination", "mode", "incoterm", "commodity", "gross_weight_kg", "ready_date")
REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "sea_fcl": _COMMON_REQUIRED + ("container_type", "container_count"),
    "sea_lcl": _COMMON_REQUIRED + ("volume_cbm",),
    "air": _COMMON_REQUIRED + ("volume_cbm",),
    "road": _COMMON_REQUIRED + ("volume_cbm",),
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# One class per value type keeps the JSON schema simple for structured outputs.
class StrFact(_Strict):
    value: Optional[str] = Field(description="Normalised value, or null if the thread never states it.")
    source_message_id: Optional[str] = Field(description="ID of the message that states the current value.")


class FloatFact(_Strict):
    value: Optional[float]
    source_message_id: Optional[str]


class IntFact(_Strict):
    value: Optional[int]
    source_message_id: Optional[str]


class ModeFact(_Strict):
    value: Optional[Mode]
    source_message_id: Optional[str]


class IncotermFact(_Strict):
    value: Optional[Incoterm]
    source_message_id: Optional[str]


class ContainerFact(_Strict):
    value: Optional[ContainerType]
    source_message_id: Optional[str]


class HandlingFact(_Strict):
    value: list[SpecialHandling] = Field(description="Empty list when the cargo needs no special handling.")
    source_message_id: Optional[str]


class Shipment(_Strict):
    origin: StrFact = Field(description="UN/LOCODE of the origin port or city, e.g. CNSHA.")
    destination: StrFact = Field(description="UN/LOCODE of the destination port or city, e.g. SEGOT.")
    mode: ModeFact
    incoterm: IncotermFact
    commodity: StrFact = Field(description="Short plain description of the goods, e.g. 'office chairs'.")
    gross_weight_kg: FloatFact = Field(description="Total gross weight in kg.")
    volume_cbm: FloatFact = Field(description="Total volume in cubic metres.")
    container_type: ContainerFact
    container_count: IntFact
    ready_date: StrFact = Field(description="Cargo ready date as YYYY-MM-DD.")
    special_handling: HandlingFact


class MessageLabel(_Strict):
    message_id: str
    message_class: MessageClass


class PartyLabel(_Strict):
    email: str
    role: PartyRole


class ThreadExtraction(_Strict):
    """Everything a system reports about one email thread."""

    is_quote_request: bool = Field(description="True if the thread asks the forwarder for a freight quote.")
    messages: list[MessageLabel]
    parties: list[PartyLabel]
    shipment: Shipment
    missing_fields: list[FieldName] = Field(
        description="Fields still needed before carriers can be asked for a rate. Empty if not a quote request."
    )


def empty_shipment() -> Shipment:
    none = {"value": None, "source_message_id": None}
    return Shipment(
        origin=StrFact(**none), destination=StrFact(**none), mode=ModeFact(**none),
        incoterm=IncotermFact(**none), commodity=StrFact(**none), gross_weight_kg=FloatFact(**none),
        volume_cbm=FloatFact(**none), container_type=ContainerFact(**none), container_count=IntFact(**none),
        ready_date=StrFact(**none), special_handling=HandlingFact(value=[], source_message_id=None),
    )


def missing_for(shipment: Shipment) -> list[str]:
    """Required fields that have no value, given the shipment's mode."""
    mode = shipment.mode.value
    if mode is None:
        required = _COMMON_REQUIRED
    else:
        required = REQUIRED_FIELDS[mode]
    return [f for f in required if getattr(shipment, f).value in (None, [])]
