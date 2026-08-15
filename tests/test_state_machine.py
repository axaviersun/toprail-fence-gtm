import pytest

from fence_gtm.models import Lead, LeadStage
from fence_gtm.state_machine import can_transition, transition, InvalidTransitionError


def test_valid_happy_path():
    lead = Lead(name="A")
    assert lead.stage == LeadStage.NEW
    transition(lead, LeadStage.QUALIFIED)
    transition(lead, LeadStage.QUOTED)
    transition(lead, LeadStage.FOLLOWING_UP)
    transition(lead, LeadStage.CLOSED_WON)
    transition(lead, LeadStage.REFERRAL)
    assert lead.stage == LeadStage.REFERRAL


def test_invalid_transition_raises_custom_error():
    lead = Lead(name="A")
    with pytest.raises(InvalidTransitionError):
        transition(lead, LeadStage.CLOSED_WON)  # NEW -> CLOSED_WON not allowed


def test_closed_lost_is_terminal():
    lead = Lead(name="A")
    transition(lead, LeadStage.CLOSED_LOST)
    with pytest.raises(InvalidTransitionError):
        transition(lead, LeadStage.QUALIFIED)


def test_can_transition_query():
    assert can_transition(LeadStage.QUOTED, LeadStage.FOLLOWING_UP)
    assert not can_transition(LeadStage.REFERRAL, LeadStage.QUOTED)
