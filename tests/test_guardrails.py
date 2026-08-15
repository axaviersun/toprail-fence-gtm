"""The 20%: permission, autonomy graduation, and guardrails."""
from fence_gtm.config import Settings
from fence_gtm.models import Action, ActionType, Channel
from fence_gtm.guardrails import Guardrails
from fence_gtm.playbook import Playbook


def _mk(action_type, channel=Channel.EMAIL):
    return Action(lead_id="lead_x", type=action_type, channel=channel)


def test_starts_in_propose_mode_with_zero_outcomes():
    s = Settings()
    g = Guardrails(s, Playbook())
    d = g.evaluate(_mk(ActionType.FOLLOWUP))
    assert d.requires_approval is True
    assert d.mode == "PROPOSE"


def test_graduates_to_autopilot_at_80pct_and_min_samples():
    s = Settings()  # threshold 0.80, min_samples 5
    pb = Playbook()
    for _ in range(4):
        pb.record_outcome("s", "email", "cost", True)
    pb.record_outcome("s", "email", "cost", False)  # 4/5 = 80%
    g = Guardrails(s, pb)
    assert g.current_mode() == "AUTOPILOT"
    d = g.evaluate(_mk(ActionType.FOLLOWUP))
    assert d.requires_approval is False


def test_stays_propose_below_threshold():
    s = Settings()
    pb = Playbook()
    for _ in range(3):
        pb.record_outcome("s", "email", "cost", True)
    pb.record_outcome("s", "email", "cost", False)  # 3/4 = 75% < 80%
    g = Guardrails(s, pb)
    assert g.current_mode() == "PROPOSE"
    assert g.evaluate(_mk(ActionType.FOLLOWUP)).requires_approval is True


def test_stays_propose_below_min_samples_even_if_100pct():
    s = Settings()
    pb = Playbook()
    for _ in range(4):
        pb.record_outcome("s", "email", "cost", True)  # 100% but only 4 samples
    g = Guardrails(s, pb)
    assert g.current_mode() == "PROPOSE"


def test_sensitive_actions_always_gated_even_in_autopilot():
    s = Settings()
    pb = Playbook()
    for _ in range(10):
        pb.record_outcome("s", "email", "cost", True)
    g = Guardrails(s, pb)
    assert g.current_mode() == "AUTOPILOT"
    for t in (ActionType.CLOSE, ActionType.CONTRACT, ActionType.DEPOSIT):
        d = g.evaluate(_mk(t))
        assert d.requires_approval is True
        assert "always requires approval" in d.reason


def test_hourly_cap_blocks_autopilot():
    s = Settings(max_outbound_per_hour=1)
    pb = Playbook()
    for _ in range(10):
        pb.record_outcome("s", "email", "cost", True)
    g = Guardrails(s, pb)
    g.register_outbound("lead_x")  # 1 outbound used this hour
    d = g.evaluate(_mk(ActionType.FOLLOWUP))
    assert d.requires_approval is True
    assert "cap" in d.reason


def test_pause_overrides_everything():
    s = Settings()
    pb = Playbook()
    for _ in range(10):
        pb.record_outcome("s", "email", "cost", True)
    g = Guardrails(s, pb)
    g.paused = True
    d = g.evaluate(_mk(ActionType.FOLLOWUP))
    assert d.requires_approval is True
    assert "paused" in d.reason
