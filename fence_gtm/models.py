"""Core domain types. Python 3.9-safe, JSON-round-trippable."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional, List, Dict, Any


def _uid(prefix: str) -> str:
    return "{}_{}".format(prefix, uuid.uuid4().hex[:10])


def _now() -> float:
    return time.time()


class LeadStage(str, Enum):
    NEW = "new"
    QUALIFIED = "qualified"
    QUOTED = "quoted"
    FOLLOWING_UP = "following_up"
    CLOSED_WON = "closed_won"
    CLOSED_LOST = "closed_lost"
    REFERRAL = "referral"


class ActionType(str, Enum):
    QUALIFY = "qualify"
    QUOTE = "quote"
    FOLLOWUP = "followup"
    CLOSE = "close"
    CONTRACT = "contract"
    DEPOSIT = "deposit"
    REVIEW_ASK = "review_ask"
    REFERRAL_ASK = "referral_ask"


class Channel(str, Enum):
    PHONE = "phone"
    EMAIL = "email"
    SMS = "sms"


class Angle(str, Enum):
    COST = "cost"
    WARRANTY = "warranty"
    RELIABILITY = "reliability"
    VALUE = "value"
    URGENCY = "urgency"


class OutcomeResult(str, Enum):
    CONVERSION = "conversion"
    MEETING = "meeting"
    REPLY = "reply"
    REJECTION = "rejection"
    NO_REPLY = "no_reply"
    UNSUBSCRIBE = "unsubscribe"


class ActionStatus(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    EDITED = "edited"
    EXECUTED = "executed"
    AUTO_EXECUTED = "auto_executed"
    FAILED = "failed"


SUCCESS_RESULTS = {OutcomeResult.CONVERSION, OutcomeResult.MEETING, OutcomeResult.REPLY}
NEGATIVE_RESULTS = {OutcomeResult.REJECTION, OutcomeResult.UNSUBSCRIBE}
NEUTRAL_RESULTS = {OutcomeResult.NO_REPLY}


def _enum(value, enum_cls):
    if value is None:
        return None
    if isinstance(value, enum_cls):
        return value
    return enum_cls(value)


@dataclass
class Lead:
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    location: Optional[str] = None
    property_type: str = "residential"
    linear_feet: float = 120.0
    material: str = "vinyl"
    terrain: str = "flat"
    budget_band: str = "mid"  # low | mid | high
    has_hoa: bool = False
    has_gate: bool = False
    photos: bool = False
    objection: Optional[str] = None
    source: str = "inbound_call"
    stage: LeadStage = LeadStage.NEW
    quote_low: Optional[float] = None
    quote_high: Optional[float] = None
    id: str = field(default_factory=lambda: _uid("lead"))
    created_at: float = field(default_factory=_now)
    notes: List[str] = field(default_factory=list)

    @property
    def segment(self) -> str:
        return "{}_{}".format(self.terrain, self.budget_band)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["stage"] = self.stage.value
        d["segment"] = self.segment
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Lead":
        d = dict(d)
        d.pop("segment", None)
        d["stage"] = _enum(d.get("stage"), LeadStage) or LeadStage.NEW
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class Estimate:
    material: str
    linear_feet: float
    terrain: str
    unit_price: float
    subtotal: float
    gate_fee: float
    hoa_fee: float
    low: float
    high: float
    confidence: str
    assumptions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Action:
    lead_id: str
    type: ActionType
    channel: Optional[Channel] = None
    angle: Optional[Angle] = None
    message: str = ""
    reasoning: str = ""
    decision_trace: Dict[str, str] = field(default_factory=dict)
    expected_effect: str = ""
    status: ActionStatus = ActionStatus.PROPOSED
    id: str = field(default_factory=lambda: _uid("act"))
    created_at: float = field(default_factory=_now)
    rationale: Optional[str] = None  # captured on reject/edit
    outcome_result: Optional[OutcomeResult] = None
    outcome_ts: Optional[float] = None
    cost: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["type"] = self.type.value
        d["channel"] = self.channel.value if self.channel else None
        d["angle"] = self.angle.value if self.angle else None
        d["status"] = self.status.value
        d["outcome_result"] = self.outcome_result.value if self.outcome_result else None
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Action":
        d = dict(d)
        d["type"] = _enum(d.get("type"), ActionType) or ActionType.FOLLOWUP
        d["channel"] = _enum(d.get("channel"), Channel)
        d["angle"] = _enum(d.get("angle"), Angle)
        d["status"] = _enum(d.get("status"), ActionStatus) or ActionStatus.PROPOSED
        d["outcome_result"] = _enum(d.get("outcome_result"), OutcomeResult)
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class ActivityEvent:
    ts: float = field(default_factory=_now)
    actor: str = "agent"  # agent | human
    kind: str = "event"  # signal|decide|propose|approve|reject|edit|execute|outcome|learn|autonomy
    lead_id: Optional[str] = None
    action_id: Optional[str] = None
    detail: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ActivityEvent":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})
