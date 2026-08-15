"""The 25%: learning must change behavior, not just store a note."""
from fence_gtm.playbook import Playbook


def test_default_baseline_is_pushy_email_cost():
    pb = Playbook()
    ch, _ = pb.choose_channel("flat_mid")
    an, _ = pb.choose_angle("flat_mid")
    assert ch == "email"
    assert an == "cost"


def test_human_directive_overrides_defaults():
    pb = Playbook()
    pb.add_directive("flat_mid", "channel", "phone", "operator: move to phone", "user_reject")
    pb.add_directive("flat_mid", "angle", "value", "operator: price-sensitive", "user_reject")
    pb.add_directive("flat_mid", "cadence", [2, 5], "operator: too pushy", "user_reject")
    assert pb.choose_channel("flat_mid")[0] == "phone"
    assert pb.choose_angle("flat_mid")[0] == "value"
    assert pb.choose_cadence("flat_mid") == [2, 5]


def test_directive_is_segment_scoped():
    pb = Playbook()
    pb.add_directive("slope_low", "channel", "phone", "x", "user_reject")
    # A different segment is unaffected.
    assert pb.choose_channel("flat_high")[0] == "email"


def test_stats_learning_shifts_selection():
    pb = Playbook()
    seg = "flat_mid"
    # Email keeps failing, phone keeps succeeding.
    for _ in range(3):
        pb.record_outcome(seg, "email", "cost", success=False)
    for _ in range(3):
        pb.record_outcome(seg, "phone", "value", success=True)
    ch, _ = pb.choose_channel(seg)
    an, _ = pb.choose_angle(seg)
    assert ch == "phone"
    assert an == "value"


def test_latest_directive_wins():
    pb = Playbook()
    pb.add_directive("s", "channel", "sms", "old", "user_reject")
    import time
    time.sleep(0.01)
    pb.add_directive("s", "channel", "phone", "new", "user_reject")
    assert pb.choose_channel("s")[0] == "phone"


def test_overall_success_rate_tracks_outcomes():
    pb = Playbook()
    for _ in range(4):
        pb.record_outcome("s", "email", "cost", True)
    pb.record_outcome("s", "email", "cost", False)
    assert pb.total_outcomes() == 5
    assert abs(pb.overall_success_rate() - 0.8) < 1e-9


def test_persistence_roundtrip():
    pb = Playbook()
    pb.add_directive("s", "angle", "warranty", "r", "user_reject")
    pb.record_outcome("s", "phone", "warranty", True)
    data = pb.to_dict()
    pb2 = Playbook.from_dict(data)
    assert pb2.choose_angle("s")[0] == "warranty"
    assert pb2.total_outcomes() == 1
    assert abs(pb2.overall_success_rate() - 1.0) < 1e-9
