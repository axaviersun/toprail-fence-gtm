"""Scripted (and optionally interactive) demo of the full self-improving GTM loop.

Default run is deterministic and safe - every human decision is pre-scripted so
the judges (or you) can watch the whole loop in one pass. Pass --interactive to
make the human decision a real prompt (approve / reject + rationale).

Safety: all outbound is SIMULATED. No real people are contacted, nothing is
published, nothing spends real money.
"""
from __future__ import annotations

import os
import sys
import time
from typing import Optional

from .config import Settings
from .memory import Memory
from .pricing import estimate
from .models import LeadStage
from .agents.gtm_agent import GtmAgent

# ---------------- console helpers ----------------
_COLORED = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str, text: str) -> str:
    return "\033[{}m{}\033[0m".format(code, text) if _COLORED else text


def h1(title: str) -> None:
    print()
    print(_c("1;36", "=" * 72))
    print(_c("1;36", "  " + title))
    print(_c("1;36", "=" * 72))


def h2(title: str) -> None:
    print()
    print(_c("1;35", "-- " + title))


def kv(key: str, value: str, color: str = "") -> None:
    pad = " " * (22 - len(key))
    if color:
        print("  {}{} {}".format(_c(color, key), pad, value))
    else:
        print("  {}{} {}".format(key, pad, value))


def say(text: str, color: str = "") -> None:
    print("  " + (_c(color, text) if color else text))


def rule() -> None:
    print(_c("90", "  " + "-" * 68))


def card(title: str, lines, accent: str = "37") -> None:
    print()
    print("  " + _c(accent, "\u250c" + "─" * 66))
    print("  " + _c(accent, "\u2502") + " " + _c("1", title))
    for k, v in lines:
        pad = " " * (20 - len(k))
        print("  " + _c(accent, "\u2502") + "  {}{} {}".format(k, pad, v))
    print("  " + _c(accent, "\u2514" + "─" * 66))


def banner() -> None:
    print(_c("1;32", "TopRail FenceGTM  -  a self-improving, permissioned GTM agent"))
    say("One closed loop: signal -> opportunity -> decide -> permission -> execute", "90")
    say("                  -> observe -> measure -> learn -> (changed next action)", "90")
    say("Outbound is SIMULATED. No real people, no real spend.", "90")


def show_config(settings: Settings) -> None:
    card("OPERATOR POLICY (env-driven)", [
        ("autonomy bar", "{:.0f}% success on >= {} outcomes".format(
            settings.autonomy_threshold * 100, settings.min_samples_for_autopilot)),
        ("always gated", ", ".join(sorted(settings.always_gated_types))),
        ("caps", "{}/lead/day, {}/hr, ${:.0f} budget".format(
            settings.max_outbound_per_lead_per_day,
            settings.max_outbound_per_hour,
            settings.max_sim_budget)),
        ("local LLM", settings.llm_model if settings.use_llm else "templates (LLM off)"),
    ], accent="34")


def show_opportunity(lead) -> None:
    est = estimate(
        lead.material, lead.linear_feet, lead.terrain,
        lead.has_gate, lead.has_hoa, lead.photos,
    )
    card("SIGNAL -> OPPORTUNITY", [
        ("customer", lead.name),
        ("segment", lead.segment),
        ("scope", "{} ft {} on {} terrain{}".format(
            int(lead.linear_feet), lead.material, lead.terrain,
            ", +gate" if lead.has_gate else "")),
        ("quote band", "${:,}-${:,} ({} confidence)".format(
            int(est.low), int(est.high), est.confidence)),
        ("source", lead.source),
    ])


def show_action(action, decision, tag: str = "", accent: str = "33") -> None:
    card(
        "AGENT ACTION {}[{}]".format(" " + tag if tag else "", decision.mode),
        [
            ("action", "{}  via  {}".format(action.type.value,
             action.channel.value if action.channel else "-")),
            ("emphasis", action.angle.value if action.angle else "-"),
            ("expected", action.expected_effect),
            ("why (channel)", action.decision_trace.get("channel", "")),
            ("why (angle)", action.decision_trace.get("angle", "")),
            ("cadence", action.decision_trace.get("cadence", "")),
            ("approval", "REQUIRED - " + decision.reason if decision.requires_approval
             else "NOT REQUIRED - " + decision.reason),
        ],
        accent=accent,
    )
    say("message: " + action.message, "90")


def show_learning(agent, learned, rationale: str) -> None:
    rule()
    say("LEARN  (feedback -> memory -> changed behavior)", "1;33")
    say("  rationale captured: " + rationale)
    for d in learned:
        say("  + directive  segment={}  {}={}".format(
            d["segment"], d["field"], d["value"]), "33")
    seg = learned[0]["segment"] if learned else None
    if seg:
        ch = agent.pb.channel_stats.get(seg, {})
        an = agent.pb.angle_stats.get(seg, {})
        if ch:
            say("  evidence    channel stats: {}".format(ch), "33")
        if an:
            say("  evidence    angle stats:   {}".format(an), "33")


def show_autonomy(agent) -> None:
    st = agent.guard.status()
    kv("mode", st["mode"], "1;32" if st["mode"] == "AUTOPILOT" else "1;31")
    kv("success", "{:.0%} on {} outcome(s)".format(
        st["success_rate"], st["total_outcomes"]))
    kv("spent", "${:.0f} / ${:.0f}".format(st["spent"], st["budget"]))
    kv("paused", str(st["paused"]))


def part_a(agent, interactive: bool) -> None:
    h1("PART A - one GTM loop, one human decision, one learning cycle")

    lead = agent.ingest_lead({
        "name": "Maria (Ridgeline)", "linear_feet": 150, "material": "vinyl",
        "terrain": "slope", "budget_band": "mid", "has_gate": True, "photos": False,
        "source": "inbound_call",
    })
    show_opportunity(lead)

    h2("1) Agent decides the next best action (naive baseline)")
    a1, d1 = agent.next_action(lead.id)
    show_action(a1, d1, tag="BEFORE", accent="31")

    h2("2) HUMAN DECISION  (Propose mode - every customer touch needs an ack)")
    rationale = ("too pushy and price-sensitive - move to phone and lead with value")
    if interactive:
        rationale = input("  reject rationale (enter to use default): ").strip() or rationale
        choice = input("  [a]pprove / [r]eject with that rationale? ").strip().lower()
        if choice.startswith("a"):
            agent.approve(a1.id)
            say("  -> approved & simulated-sent (loop continues below)", "32")
        else:
            _reject_and_learn(agent, a1.id, rationale)
    else:
        _reject_and_learn(agent, a1.id, rationale)

    h2("3) Agent re-decides for the SAME segment (AFTER)")
    a2, d2 = agent.next_action(lead.id)
    changed = []
    if a1.channel and a2.channel and a1.channel.value != a2.channel.value:
        changed.append("channel {} -> {}".format(a1.channel.value, a2.channel.value))
    if a1.angle and a2.angle and a1.angle.value != a2.angle.value:
        changed.append("angle {} -> {}".format(a1.angle.value, a2.angle.value))
    show_action(a2, d2, tag="AFTER", accent="32")
    if changed:
        say("  BEHAVIOR CHANGED: " + "  |  ".join(changed), "1;32")

    h2("4) Human approves the revised action; agent executes (simulated)")
    agent.approve(a2.id)
    last = agent.channels.last()
    say("  simulated {} send -> '{}'".format(last["channel"], last["to"]), "90")

    h2("5) Outcome observed; agent measures + learns")
    res = agent.record_outcome(a2.id, "reply", "called back - asked for a site walk")
    kv("outcome", res["result"] + " (success={})".format(res["success"]),
       "32" if res["success"] else "31")
    kv("success rate", "{:.0%}".format(res["success_rate"]))
    kv("mode", res["mode"])
    kv("lead stage", lead.stage.value)


def _reject_and_learn(agent, action_id, rationale):
    learned = agent.reject(action_id, rationale)
    show_learning(agent, learned, rationale)


def part_b(agent) -> None:
    h1("PART B - autonomy graduation: 80% success unlocks autopilot")
    say("Policy: stay in PROPOSE until >= {:.0f}% success on >= {} outcomes.".format(
        agent.settings.autonomy_threshold * 100,
        agent.settings.min_samples_for_autopilot), "90")
    show_autonomy(agent)

    # 3 clean wins on top of Part A's 1 win + 1 loss -> 4/5 = 80% at 5 samples.
    results = ["reply", "reply", "reply"]
    for i, r in enumerate(results, 1):
        lead = agent.ingest_lead({
            "name": "Customer {}".format(i), "linear_feet": 120,
            "material": "vinyl", "terrain": "flat", "budget_band": "mid",
            "source": "webform",
        })
        a, d = agent.next_action(lead.id)
        agent.approve(a.id)
        res = agent.record_outcome(a.id, r, "simulated positive reply")
        st = agent.guard.status()
        flag = "  <-- GRADUATES TO AUTOPILOT" if st["mode"] == "AUTOPILOT" else ""
        say("  batch lead {} : {}  ->  success {:.0%} on {}  mode={}{}".format(
            i, r, st["success_rate"], st["total_outcomes"], st["mode"], flag),
            "1;32" if st["mode"] == "AUTOPILOT" else "37")

    h2("Autopilot in effect: a new lead's action auto-executes, no approval")
    lead = agent.ingest_lead({
        "name": "Auto-lead", "linear_feet": 140, "material": "wood",
        "terrain": "hilly", "budget_band": "high", "source": "referral",
    })
    before = len(agent.channels.sent)
    a, d = agent.next_action(lead.id)
    show_action(a, d, tag="AUTO", accent="32")
    say("  no human ack required; simulated send fired "
        "({} -> {} sends)".format(before, len(agent.channels.sent)), "32")
    kv("status", a.status.value, "1;32")
    show_autonomy(agent)


def debrief(agent) -> None:
    h1("DEBRIEF - what the agent learned and what it does next")
    say("ACTIVITY TRAIL (last 12)", "1;36")
    for ev in agent.m.activity[-12:]:
        mark = {"signal": "S", "decide": "D", "propose": "P", "approve": "A",
                "reject": "R", "edit": "E", "execute": "X", "outcome": "O",
                "learn": "L", "autonomy": "Z"}.get(ev.kind, "?")
        who = "human" if ev.actor == "human" else "agent"
        say("  [{mark}] {who:5s} {detail}".format(
            mark=mark, who=who, detail=ev.detail), "90")

    say("", "")
    say("PLAYBOOK (the memory that changes behavior)", "1;36")
    pb = agent.pb
    if pb.channel_stats:
        for seg, ch in pb.channel_stats.items():
            say("  channel  {}  {}".format(seg, ch), "90")
    if pb.angle_stats:
        for seg, an in pb.angle_stats.items():
            say("  angle    {}  {}".format(seg, an), "90")
    for d in pb.directives:
        say("  DIRECTIVE {}  {}={}  ({})".format(
            d.segment, d.field, d.value, d.rationale), "33")

    say("", "")
    say("MEASURE (polars over the activity)", "1;36")
    m = agent.m.metrics()
    kv("outcomes", str(m["n"]))
    kv("successes", str(m["successes"]))
    kv("success rate", "{:.0%}".format(m["success_rate"]))
    for row in m.get("by_channel", []):
        kv("  " + str(row.get("channel")),
           "{} ok / {} total".format(row.get("successes"), row.get("n")), "90")

    say("", "")
    say("NEXT: the same signal now routes to the learned channel/angle - "
        "no rework, no human prompting.", "1;32")
    print()


def run(interactive: bool = False) -> None:
    data_dir = os.path.join("data", "demo")
    mem = Memory(data_dir)
    mem.reset()
    settings = Settings(data_dir=data_dir)
    agent = GtmAgent(mem, settings)

    banner()
    show_config(settings)
    part_a(agent, interactive)
    part_b(agent)
    debrief(agent)
    print(_c("1;32", "Demo complete. Loop closed, behavior changed, autonomy earned."))
