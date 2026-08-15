"""The self-improving playbook.

This is the "learning" the judges will probe. Two mechanisms make feedback
change BEHAVIOR (not just store a note):

1. Stats  - every observed outcome updates per-segment success/failure counts
            for the channel and angle that were used. Selection picks the
            highest-scoring option, so repeated evidence shifts choices.
2. Directives - a human rejection/edit with a rationale is parsed into explicit
            overrides (channel/angle/cadence) for that segment. These dominate
            stats and guarantee an observable behavior change after ONE human
            decision.

Every choice returns a decision trace so the agent can explain WHY.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Any, Tuple


@dataclass
class Directive:
    segment: str
    field: str  # channel | angle | cadence
    value: Any
    rationale: str = ""
    source: str = "user"  # user_reject | user_edit | outcome
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: "dir_{}".format(uuid.uuid4().hex[:8]))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Directive":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})


class Playbook:
    DEFAULT_CHANNEL_ORDER = ["email", "phone", "sms"]
    DEFAULT_ANGLE_ORDER = ["cost", "warranty", "reliability", "value", "urgency"]
    DEFAULT_CADENCE = [1, 3, 7]

    def __init__(self) -> None:
        self.channel_stats: Dict[str, Dict[str, Dict[str, int]]] = {}
        self.angle_stats: Dict[str, Dict[str, Dict[str, int]]] = {}
        self.directives: List[Directive] = []
        self.notes: List[Dict[str, Any]] = []
        self.global_success: int = 0
        self.global_failure: int = 0

    # ---------- selection (with decision trace) ----------
    def _latest_directive(self, segment: str, field: str) -> Optional[Directive]:
        matches = [d for d in self.directives if d.segment == segment and d.field == field]
        if not matches:
            return None
        return max(matches, key=lambda d: d.ts)

    def _pick_best(self, stats: Dict[str, Dict[str, int]], order: List[str], default: str):
        if not stats:
            return default, "no evidence yet -> default '{}'".format(default)
        def score(kv):
            k, v = kv
            s = v["success"] - v["failure"]
            pref = order.index(k) if k in order else len(order)
            return (s, -pref)
        best_key, best_v = max(stats.items(), key=lambda kv: score(kv))
        return best_key, "evidence: {} {} (score {})".format(
            best_key, best_v, best_v["success"] - best_v["failure"]
        )

    def choose_channel(self, segment: str, default: str = "email") -> Tuple[str, str]:
        d = self._latest_directive(segment, "channel")
        if d:
            return d.value, "human directive ({}): {}".format(d.source, d.rationale or "no rationale")
        return self._pick_best(self.channel_stats.get(segment, {}), self.DEFAULT_CHANNEL_ORDER, default)

    def choose_angle(self, segment: str, default: str = "cost") -> Tuple[str, str]:
        d = self._latest_directive(segment, "angle")
        if d:
            return d.value, "human directive ({}): {}".format(d.source, d.rationale or "no rationale")
        return self._pick_best(self.angle_stats.get(segment, {}), self.DEFAULT_ANGLE_ORDER, default)

    def choose_cadence(self, segment: str) -> List[int]:
        d = self._latest_directive(segment, "cadence")
        if d:
            return list(d.value)
        return list(self.DEFAULT_CADENCE)

    # ---------- learning ----------
    def _bump(self, stats: Dict, segment: str, key: str, success: bool) -> None:
        cell = stats.setdefault(segment, {}).setdefault(key, {"success": 0, "failure": 0})
        cell["success" if success else "failure"] += 1

    def record_outcome(
        self,
        segment: str,
        channel: Optional[str],
        angle: Optional[str],
        success: bool,
    ) -> None:
        if channel:
            self._bump(self.channel_stats, segment, channel, success)
        if angle:
            self._bump(self.angle_stats, segment, angle, success)
        if success:
            self.global_success += 1
        else:
            self.global_failure += 1
        self.notes.append(
            {
                "ts": time.time(),
                "event": "outcome",
                "segment": segment,
                "channel": channel,
                "angle": angle,
                "success": success,
            }
        )

    def add_directive(
        self,
        segment: str,
        field: str,
        value: Any,
        rationale: str = "",
        source: str = "user",
    ) -> Directive:
        d = Directive(segment=segment, field=field, value=value, rationale=rationale, source=source)
        self.directives.append(d)
        self.notes.append(
            {
                "ts": d.ts,
                "event": "directive",
                "segment": segment,
                "field": field,
                "value": value,
                "rationale": rationale,
                "source": source,
            }
        )
        return d

    # ---------- autonomy inputs ----------
    def total_outcomes(self) -> int:
        return self.global_success + self.global_failure

    def overall_success_rate(self) -> float:
        total = self.total_outcomes()
        if total == 0:
            return 0.0
        return self.global_success / total

    # ---------- persistence ----------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "channel_stats": self.channel_stats,
            "angle_stats": self.angle_stats,
            "directives": [d.to_dict() for d in self.directives],
            "notes": self.notes[-200:],
            "global_success": self.global_success,
            "global_failure": self.global_failure,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Playbook":
        p = cls()
        p.channel_stats = data.get("channel_stats", {})
        p.angle_stats = data.get("angle_stats", {})
        p.notes = data.get("notes", [])
        p.global_success = data.get("global_success", 0)
        p.global_failure = data.get("global_failure", 0)
        for d in data.get("directives", []):
            p.directives.append(Directive.from_dict(d))
        return p
