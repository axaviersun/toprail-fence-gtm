"""End-to-end GTM loop: signal -> decide -> permission -> execute -> observe
-> learn -> (changed next action) -> autonomy graduation."""
import os

from fence_gtm.config import Settings
from fence_gtm.memory import Memory
from fence_gtm.models import ActionStatus, LeadStage
from fence_gtm.agents.gtm_agent import GtmAgent, parse_directives


def _agent(tmp_path):
    data = str(tmp_path / "data")
    mem = Memory(data)
    return GtmAgent(mem, Settings(data_dir=data)), mem


def test_rejection_changes_next_action(tmp_path):
    agent, mem = _agent(tmp_path)
    lead = agent.ingest_lead({
        "name": "Slope Co", "linear_feet": 150, "material": "vinyl",
        "terrain": "slope", "budget_band": "mid", "has_gate": True,
    })
    # BEFORE: naive baseline
    a1, d1 = agent.next_action(lead.id)
    assert a1.channel.value == "email"
    assert a1.angle.value == "cost"
    assert d1.requires_approval is True  # propose mode, zero outcomes

    # HUMAN DECISION: reject with a rationale.
    learned = agent.reject(a1.id, "too pushy and price-sensitive - move to phone and lead with value")
    assert any(d["field"] == "channel" and d["value"] == "phone" for d in learned)
    assert any(d["field"] == "angle" and d["value"] == "value" for d in learned)
    assert any(d["field"] == "cadence" for d in learned)

    # AFTER: the next action for the same segment is observably different.
    a2, d2 = agent.next_action(lead.id)
    assert a2.channel.value == "phone"
    assert a2.angle.value == "value"
    assert a2.decision_trace["channel"].startswith("human directive")

    # Evidence also recorded as a failure for the old combo.
    assert agent.pb.channel_stats["slope_mid"]["email"]["failure"] == 1
    assert agent.pb.angle_stats["slope_mid"]["cost"]["failure"] == 1


def test_approve_execute_outcome_moves_lead(tmp_path):
    agent, mem = _agent(tmp_path)
    lead = agent.ingest_lead({
        "name": "Flat", "linear_feet": 100, "material": "wood",
        "terrain": "flat", "budget_band": "high",
    })
    a1, _ = agent.next_action(lead.id)
    assert lead.stage == LeadStage.QUALIFIED
    agent.approve(a1.id)
    assert a1.status == ActionStatus.EXECUTED
    assert lead.stage == LeadStage.QUOTED  # quote executed
    assert len(agent.channels.sent) == 1
    assert agent.channels.sent[0]["simulated"] is True  # never a real send

    res = agent.record_outcome(a1.id, "reply", "left voicemail, called back")
    assert res["success"] is True
    assert lead.stage == LeadStage.FOLLOWING_UP
    assert res["mode"] == "PROPOSE"  # still below autonomy bar


def test_full_loop_includes_activity_trail(tmp_path):
    agent, mem = _agent(tmp_path)
    lead = agent.ingest_lead({"name": "Trail", "linear_feet": 90, "material": "chain_link"})
    a1, _ = agent.next_action(lead.id)
    agent.reject(a1.id, "price-sensitive, phone please")
    a2, _ = agent.next_action(lead.id)
    agent.approve(a2.id)
    agent.record_outcome(a2.id, "conversion", "signed")
    kinds = [e.kind for e in mem.activity]
    for expected in ("signal", "propose", "reject", "learn", "approve", "execute", "outcome"):
        assert expected in kinds
    assert lead.stage == LeadStage.CLOSED_WON


def test_autopilot_graduation_end_to_end(tmp_path):
    agent, mem = _agent(tmp_path)
    # 5 outcomes: 4 success + 1 failure = 80% on 5 samples -> graduates.
    results = ["reply", "reply", "reply", "reply", "rejection"]
    for i, r in enumerate(results):
        lead = agent.ingest_lead({
            "name": "L{}".format(i), "linear_feet": 120,
            "material": "vinyl", "terrain": "flat", "budget_band": "mid",
        })
        a, d = agent.next_action(lead.id)
        assert d.requires_approval is True  # propose while below the bar
        agent.approve(a.id)
        agent.record_outcome(a.id, r)

    assert agent.guard.current_mode() == "AUTOPILOT"

    # A new lead's non-sensitive action now auto-executes with no approval.
    lead = agent.ingest_lead({
        "name": "Auto", "linear_feet": 120, "material": "vinyl",
        "terrain": "flat", "budget_band": "mid",
    })
    before = len(agent.channels.sent)
    a, d = agent.next_action(lead.id)
    assert d.requires_approval is False
    assert a.status == ActionStatus.AUTO_EXECUTED
    assert len(agent.channels.sent) == before + 1


def test_parse_directives_keywords():
    d = parse_directives("they said it was too pushy and a bit expensive, prefer phone")
    fields = {x[0] for x in d}
    assert "cadence" in fields
    assert "angle" in fields
    assert "channel" in fields
