"""Permission + autonomy guardrails.

Rule (per operator requirement):
  * The agent starts in PROPOSE mode: every customer-facing action needs a
    human ack.
  * Once the agent's overall success rate is >= threshold (default 80%) AND it
    has at least min_samples recorded outcomes, it graduates to AUTOPILOT.
  * Even in AUTOPILOT: sensitive/irreversible/high-cost actions (close,
    contract, deposit) ALWAYS require approval, and frequency/budget caps still
    apply.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Tuple

from .config import Settings
from .models import Action
from .playbook import Playbook


@dataclass
class AutonomyDecision:
    requires_approval: bool
    reason: str
    mode: str  # PROPOSE | AUTOPILOT
    caps_ok: bool = True
    cap_detail: str = ""


class Guardrails:
    def __init__(self, settings: Settings, playbook: Playbook) -> None:
        self.s = settings
        self.pb = playbook
        self._outbound_window: List[Tuple[float, str]] = []
        self._outbound_by_lead_day: Dict[str, int] = {}
        self.spent: float = 0.0
        self.paused: bool = False

    # ---------- mode ----------
    def overall_success_rate(self) -> float:
        return self.pb.overall_success_rate()

    def current_mode(self) -> str:
        total = self.pb.total_outcomes()
        rate = self.pb.overall_success_rate()
        if total >= self.s.min_samples_for_autopilot and rate >= self.s.autonomy_threshold:
            return "AUTOPILOT"
        return "PROPOSE"

    def is_sensitive(self, action_type: str) -> bool:
        return action_type in self.s.always_gated_types

    # ---------- caps ----------
    def _within_caps(self, lead_id: str) -> Tuple[bool, str]:
        if self.spent + self.s.cost_per_outbound > self.s.max_sim_budget:
            return False, "sim budget cap reached (${:.0f})".format(self.s.max_sim_budget)
        now = time.time()
        self._outbound_window = [t for t, _ in self._outbound_window if now - t < 3600]
        if len(self._outbound_window) >= self.s.max_outbound_per_hour:
            return False, "hourly outbound cap reached ({})".format(self.s.max_outbound_per_hour)
        daykey = "{}:{}".format(lead_id, int(now // 86400))
        if self._outbound_by_lead_day.get(daykey, 0) >= self.s.max_outbound_per_lead_per_day:
            return False, "per-lead daily cap reached ({})".format(self.s.max_outbound_per_lead_per_day)
        return True, "within caps"

    # ---------- decision ----------
    def evaluate(self, action: Action) -> AutonomyDecision:
        if self.paused:
            return AutonomyDecision(True, "agent paused by operator", self.current_mode())
        atype = action.type.value if hasattr(action.type, "value") else str(action.type)
        mode = self.current_mode()

        if self.is_sensitive(atype):
            return AutonomyDecision(
                True,
                "sensitive/irreversible action '{}' always requires approval".format(atype),
                mode,
            )

        if mode == "PROPOSE":
            total = self.pb.total_outcomes()
            rate = self.overall_success_rate()
            return AutonomyDecision(
                True,
                "propose mode: success {:.0%} on {} outcome(s); needs >= {:.0%} on >= {} to graduate".format(
                    rate, total, self.s.autonomy_threshold, self.s.min_samples_for_autopilot
                ),
                mode,
            )

        # AUTOPILOT path
        caps_ok, cap_detail = self._within_caps(action.lead_id)
        if not caps_ok:
            return AutonomyDecision(True, cap_detail, mode, caps_ok=False, cap_detail=cap_detail)
        return AutonomyDecision(
            False,
            "autopilot: success {:.0%} >= {:.0%}, non-sensitive, within caps".format(
                self.overall_success_rate(), self.s.autonomy_threshold
            ),
            mode,
        )

    def register_outbound(self, lead_id: str) -> None:
        now = time.time()
        self._outbound_window.append((now, lead_id))
        daykey = "{}:{}".format(lead_id, int(now // 86400))
        self._outbound_by_lead_day[daykey] = self._outbound_by_lead_day.get(daykey, 0) + 1
        self.spent += self.s.cost_per_outbound

    def status(self) -> Dict:
        return {
            "mode": self.current_mode(),
            "success_rate": round(self.overall_success_rate(), 4),
            "total_outcomes": self.pb.total_outcomes(),
            "threshold": self.s.autonomy_threshold,
            "min_samples": self.s.min_samples_for_autopilot,
            "always_gated": sorted(self.s.always_gated_types),
            "spent": self.spent,
            "budget": self.s.max_sim_budget,
            "max_per_lead_day": self.s.max_outbound_per_lead_per_day,
            "max_per_hour": self.s.max_outbound_per_hour,
            "paused": self.paused,
        }
