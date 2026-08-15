"""Lead lifecycle state machine with a custom error type."""
from __future__ import annotations

from typing import Dict, Set
from .models import Lead, LeadStage


class InvalidTransitionError(Exception):
    def __init__(self, frm: str, to: str):
        self.frm = frm
        self.to = to
        super(InvalidTransitionError, self).__init__(
            "invalid lead transition: {} -> {}".format(frm, to)
        )


ALLOWED: Dict[LeadStage, Set[LeadStage]] = {
    LeadStage.NEW: {LeadStage.QUALIFIED, LeadStage.CLOSED_LOST},
    LeadStage.QUALIFIED: {LeadStage.QUOTED, LeadStage.CLOSED_LOST},
    LeadStage.QUOTED: {LeadStage.FOLLOWING_UP, LeadStage.CLOSED_WON, LeadStage.CLOSED_LOST},
    LeadStage.FOLLOWING_UP: {LeadStage.QUOTED, LeadStage.CLOSED_WON, LeadStage.CLOSED_LOST, LeadStage.REFERRAL},
    LeadStage.CLOSED_WON: {LeadStage.REFERRAL},
    LeadStage.CLOSED_LOST: set(),
    LeadStage.REFERRAL: set(),
}


def can_transition(frm: LeadStage, to: LeadStage) -> bool:
    return to in ALLOWED.get(frm, set())


def transition(lead: Lead, to: LeadStage) -> Lead:
    frm = lead.stage
    if not can_transition(frm, to):
        raise InvalidTransitionError(frm.value, to.value)
    lead.stage = to
    return lead
