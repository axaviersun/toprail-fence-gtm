"""GtmAgent - owns one closed GTM loop for the fencing vertical.

    signal -> opportunity -> decide -> permission -> execute
           -> observe -> measure -> learn -> (changed next action)

Every step is logged to the activity trail. The agent NEVER contacts real
people: outbound is simulated. All autonomy is governed by Guardrails.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Any, Tuple

from ..config import Settings
from ..models import (
    Lead,
    Action,
    ActionType,
    Channel,
    Angle,
    OutcomeResult,
    ActionStatus,
    LeadStage,
    SUCCESS_RESULTS,
)
from ..pricing import estimate
from ..state_machine import transition, InvalidTransitionError
from ..playbook import Playbook
from ..guardrails import Guardrails, AutonomyDecision
from ..memory import Memory
from ..integrations.channel import SimulatedChannels
from ..integrations.llm import LLM


# stage -> the action the agent takes next
STAGE_ACTION: Dict[LeadStage, ActionType] = {
    LeadStage.QUALIFIED: ActionType.QUOTE,
    LeadStage.QUOTED: ActionType.FOLLOWUP,
    LeadStage.FOLLOWING_UP: ActionType.FOLLOWUP,
    LeadStage.CLOSED_WON: ActionType.REFERRAL_ASK,
}

ANGLE_LINES: Dict[str, str] = {
    "warranty": "We back every install with a 10-year warranty - that's in writing.",
    "cost": "I'll make sure you get the fairest price for your exact situation.",
    "reliability": "We're a local crew - on time, clean, and we stand behind every foot.",
    "value": "Beyond the sticker price, this is built to last 20+ years with zero fuss.",
    "urgency": "Our install schedule is filling up for next month.",
}

EXPECTED_EFFECT: Dict[ActionType, str] = {
    ActionType.QUOTE: "customer accepts or counters the quote",
    ActionType.FOLLOWUP: "reopens the conversation; a reply or a booked site walk",
    ActionType.REVIEW_ASK: "a 5-star review",
    ActionType.REFERRAL_ASK: "a warm intro to a neighbor",
    ActionType.CLOSE: "signed contract + deposit",
    ActionType.CONTRACT: "signed contract",
    ActionType.DEPOSIT: "deposit collected",
    ActionType.QUALIFY: "qualified lead",
}

# Free-text rejection rationale -> explicit playbook directives.
REJECTION_HINTS: List[Tuple[re.Pattern, List[Tuple[str, Any, str]]]] = [
    (
        re.compile(r"pushy|aggressive|too (much|many)|spam|over-(email|text)", re.I),
        [("cadence", [2, 5], "operator: cadence felt too aggressive")],
    ),
    (
        re.compile(r"price|cost|expensive|budget|afford|cheaper", re.I),
        [("angle", "value", "operator: price-sensitive, lead with value not price")],
    ),
    (
        re.compile(r"\bphone\b|\bcall\b|\bvoice\b", re.I),
        [("channel", "phone", "operator: move this segment to phone")],
    ),
    (
        re.compile(r"\bemail\b", re.I),
        [("channel", "email", "operator: keep this segment on email")],
    ),
    (
        re.compile(r"warranty|guarantee", re.I),
        [("angle", "warranty", "operator: emphasize the warranty")],
    ),
    (
        re.compile(r"reliab|trust|reputation|review", re.I),
        [("angle", "reliability", "operator: emphasize reliability/track record")],
    ),
]


def parse_directives(rationale: str) -> List[Tuple[str, Any, str]]:
    out: List[Tuple[str, Any, str]] = []
    for pattern, directives in REJECTION_HINTS:
        if pattern.search(rationale):
            out.extend(directives)
    return out


class GtmAgent:
    def __init__(
        self,
        memory: Memory,
        settings: Optional[Settings] = None,
        channels: Optional[SimulatedChannels] = None,
        llm: Optional[LLM] = None,
    ) -> None:
        self.settings = settings or Settings()
        self.m = memory
        self.pb: Playbook = memory.playbook
        self.guard = Guardrails(self.settings, self.pb)
        self.channels = channels or SimulatedChannels()
        self.llm = llm or LLM(self.settings)

    # ---------------- signal -> opportunity ----------------
    def ingest_lead(self, data: Dict[str, Any]) -> Lead:
        lead = Lead(**{k: v for k, v in data.items() if k in Lead.__dataclass_fields__})
        # Inbound voice intake already qualifies the lead (Alex on the phone).
        if lead.stage == LeadStage.NEW:
            lead.stage = LeadStage.QUALIFIED
        self.m.add_lead(lead)
        self.m.log(
            "signal",
            lead_id=lead.id,
            detail="opportunity ingested from {}: {} ft {} on {} terrain".format(
                lead.source, int(lead.linear_feet), lead.material, lead.terrain
            ),
            payload={"segment": lead.segment},
        )
        return lead

    # ---------------- decide ----------------
    def _compose_message(self, lead: Lead, atype: ActionType, angle: Angle) -> str:
        est = estimate(
            lead.material, lead.linear_feet, lead.terrain, lead.has_gate, lead.has_hoa, lead.photos
        )
        price = "${:,}-${:,}".format(int(est.low), int(est.high))
        angle_line = ANGLE_LINES.get(angle.value, ANGLE_LINES["warranty"])
        if atype == ActionType.QUOTE:
            text = (
                "Hi {name}, Alex from TopRail here. Per our call: {feet} ft of "
                "{material} on {terrain} terrain{gate}. Your quote is {price} "
                "({conf}). {angle} Any questions?"
            ).format(
                name=lead.name,
                feet=int(lead.linear_feet),
                material=lead.material,
                terrain=lead.terrain,
                gate=" plus a gate" if lead.has_gate else "",
                price=price,
                conf=est.confidence + " confidence",
                angle=angle_line,
            )
        elif atype == ActionType.FOLLOWUP:
            text = (
                "Hi {name}, Alex from TopRail - checking in on your {material} "
                "fence ({price}). {angle} I can hold this price through the end "
                "of the month if it helps."
            ).format(name=lead.name, material=lead.material, price=price, angle=angle_line)
        elif atype == ActionType.REFERRAL_ASK:
            text = (
                "Hi {name}, your fence is looking great. If a neighbor is thinking "
                "about a fence, I'd love the intro - and I'll take 10% off your "
                "next project for the referral."
            ).format(name=lead.name)
        else:
            text = "Hi {name}, Alex from TopRail here.".format(name=lead.name)
        return self.llm.personalize(lead, atype, angle, text)

    def next_action(self, lead_id: str) -> Tuple[Action, AutonomyDecision]:
        lead = self.m.get_lead(lead_id)
        if lead is None:
            raise KeyError("unknown lead: {}".format(lead_id))
        atype = STAGE_ACTION.get(lead.stage)
        if atype is None:
            raise ValueError("no next action defined for stage {}".format(lead.stage.value))

        channel_name, channel_trace = self.pb.choose_channel(lead.segment)
        angle_name, angle_trace = self.pb.choose_angle(lead.segment)
        cadence = self.pb.choose_cadence(lead.segment)

        channel = Channel(channel_name) if channel_name in Channel._value2member_map_ else None
        angle = Angle(angle_name) if angle_name in Angle._value2member_map_ else None

        action = Action(
            lead_id=lead.id,
            type=atype,
            channel=channel,
            angle=angle,
            message=self._compose_message(lead, atype, angle or Angle.WARRANTY),
            reasoning="stage {} -> {}; channel {}; angle {}".format(
                lead.stage.value, atype.value, channel_name, angle_name
            ),
            decision_trace={
                "type": "stage-driven ({} -> {})".format(lead.stage.value, atype.value),
                "channel": channel_trace,
                "angle": angle_trace,
                "cadence": str(cadence),
            },
            expected_effect=EXPECTED_EFFECT[atype],
        )
        decision = self.guard.evaluate(action)

        self.m.add_action(action)
        if decision.requires_approval:
            action.status = ActionStatus.PROPOSED
            self.m.log(
                "propose",
                lead_id=lead.id,
                action_id=action.id,
                detail="PROPOSED {} via {}/{} - needs approval: {}".format(
                    atype.value,
                    channel_name,
                    angle_name,
                    decision.reason,
                ),
                payload=action.decision_trace,
            )
        else:
            action.status = ActionStatus.AUTO_EXECUTED
            self.execute(action)
            self.m.log(
                "autonomy",
                lead_id=lead.id,
                action_id=action.id,
                detail="AUTO-EXECUTED {} via {}/{} - {}".format(
                    atype.value, channel_name, angle_name, decision.reason
                ),
                payload=action.decision_trace,
            )
        return action, decision

    # ---------------- permission: human ack ----------------
    def approve(self, action_id: str) -> Action:
        action = self.m.get_action(action_id)
        if action is None:
            raise KeyError("unknown action: {}".format(action_id))
        action.status = ActionStatus.APPROVED
        self.m.log("approve", actor="human", lead_id=action.lead_id, action_id=action.id,
                  detail="APPROVED {}".format(action.type.value))
        self.execute(action)
        return action

    def reject(self, action_id: str, rationale: str = "") -> List[Dict[str, Any]]:
        action = self.m.get_action(action_id)
        if action is None:
            raise KeyError("unknown action: {}".format(action_id))
        action.status = ActionStatus.REJECTED
        action.rationale = rationale
        self.m.log("reject", actor="human", lead_id=action.lead_id, action_id=action.id,
                  detail="REJECTED {}: {}".format(action.type.value, rationale),
                  payload={"rationale": rationale})
        learned = self._learn_from_rejection(action, rationale)
        return learned

    def edit(self, action_id: str, edits: Dict[str, Any]) -> List[Dict[str, Any]]:
        action = self.m.get_action(action_id)
        if action is None:
            raise KeyError("unknown action: {}".format(action_id))
        lead = self.m.get_lead(action.lead_id)
        if "channel" in edits and edits["channel"] in Channel._value2member_map_:
            action.channel = Channel(edits["channel"])
        if "angle" in edits and edits["angle"] in Angle._value2member_map_:
            action.angle = Angle(edits["angle"])
        if "message" in edits and edits["message"]:
            action.message = str(edits["message"])
        action.status = ActionStatus.EDITED
        self.m.log("edit", actor="human", lead_id=action.lead_id, action_id=action.id,
                  detail="EDITED action: {}".format(list(edits.keys())),
                  payload=edits)
        learned = []
        if lead is not None:
            if "channel" in edits:
                d = self.pb.add_directive(lead.segment, "channel", edits["channel"],
                                         "operator edit", "user_edit")
                learned.append(d.to_dict())
            if "angle" in edits:
                d = self.pb.add_directive(lead.segment, "angle", edits["angle"],
                                         "operator edit", "user_edit")
                learned.append(d.to_dict())
        return learned

    # ---------------- execute (simulated) ----------------
    def execute(self, action: Action) -> Dict[str, Any]:
        lead = self.m.get_lead(action.lead_id)
        to = lead.name if lead else action.lead_id
        rec = self.channels.send(
            action.channel.value if action.channel else "phone", to, action.message
        )
        # Preserve the AUTO_EXECUTED marker set by the autopilot path; everything
        # else (human-approved) records as a plain EXECUTED.
        if action.status != ActionStatus.AUTO_EXECUTED:
            action.status = ActionStatus.EXECUTED
        action.cost = self.settings.cost_per_outbound
        self.guard.register_outbound(action.lead_id)
        # QUOTE execution moves the lead forward.
        if action.type == ActionType.QUOTE and lead is not None and lead.stage == LeadStage.QUALIFIED:
            transition(lead, LeadStage.QUOTED)
        self.m.log("execute", lead_id=action.lead_id, action_id=action.id,
                  detail="simulated {} send to {}".format(
                      action.channel.value if action.channel else "phone", to),
                  payload={"simulated": rec["simulated"], "message": action.message})
        return rec

    # ---------------- observe ----------------
    def record_outcome(self, action_id: str, result: str, detail: str = "") -> Dict[str, Any]:
        action = self.m.get_action(action_id)
        if action is None:
            raise KeyError("unknown action: {}".format(action_id))
        res = OutcomeResult(result)
        action.outcome_result = res
        import time as _t
        action.outcome_ts = _t.time()
        success = res in SUCCESS_RESULTS
        lead = self.m.get_lead(action.lead_id)
        segment = lead.segment if lead else "unknown"
        self.pb.record_outcome(
            segment,
            action.channel.value if action.channel else None,
            action.angle.value if action.angle else None,
            success,
        )
        if lead is not None:
            target = self._stage_for(res)
            if target is not None:
                try:
                    transition(lead, target)
                except InvalidTransitionError:
                    pass
        self.m.log("outcome", lead_id=action.lead_id, action_id=action.id,
                  detail="outcome={} ({}): {}".format(res.value, "success" if success else "not success", detail),
                  payload={"result": res.value, "success": success})
        return {
            "result": res.value,
            "success": success,
            "success_rate": round(self.guard.overall_success_rate(), 4),
            "mode": self.guard.current_mode(),
            "total_outcomes": self.pb.total_outcomes(),
        }

    @staticmethod
    def _stage_for(res: OutcomeResult) -> Optional[LeadStage]:
        if res == OutcomeResult.CONVERSION:
            return LeadStage.CLOSED_WON
        if res == OutcomeResult.MEETING:
            return LeadStage.FOLLOWING_UP
        if res == OutcomeResult.REPLY:
            return LeadStage.FOLLOWING_UP
        if res in (OutcomeResult.REJECTION, OutcomeResult.UNSUBSCRIBE):
            return LeadStage.CLOSED_LOST
        return None  # NO_REPLY: no stage change

    # ---------------- learn ----------------
    def _learn_from_rejection(self, action: Action, rationale: str) -> List[Dict[str, Any]]:
        lead = self.m.get_lead(action.lead_id)
        if lead is None:
            return []
        segment = lead.segment
        learned: List[Dict[str, Any]] = []
        # 1) Evidence: this channel/angle just failed for this segment.
        if action.channel or action.angle:
            self.pb.record_outcome(
                segment,
                action.channel.value if action.channel else None,
                action.angle.value if action.angle else None,
                False,
            )
        # 2) Explicit directives parsed from the operator's rationale.
        for field, value, why in parse_directives(rationale):
            d = self.pb.add_directive(segment, field, value, why, "user_reject")
            learned.append(d.to_dict())
        self.m.log("learn", lead_id=lead.id, action_id=action.id,
                  detail="playbook updated from rejection: {} directive(s)".format(len(learned)),
                  payload={"directives": learned, "rationale": rationale})
        return learned

    # ---------------- knowledge (editable LLM knowledge) ----------------
    DEFAULT_KNOWLEDGE = {
        "persona": "You are Alex, a senior fence sales partner at TopRail Fence Co. Talk like an experienced expert, not a bot. Warm, concise, confident.",
        "pillars": "Lead with Cost, Warranty, and Reliability - unless the customer's objection points elsewhere.",
        "warranty": "10-year workmanship and material warranty, in writing.",
        "pricing_note": "Slope/hilly terrain raises installed cost; a gate adds a fixed fee; HOA adds permit/coordination.",
        "coverage": "Serves Ridgeline, CO and the surrounding 25 miles.",
        "voice_style": "Short conversational voice lines. One question at a time. No jargon.",
    }

    def seed_knowledge(self) -> None:
        existing = self.m.get_knowledge()
        for k, v in self.DEFAULT_KNOWLEDGE.items():
            if k not in existing:
                self.m.set_knowledge(k, v)

    def _system_prompt(self) -> str:
        lines = ["You are acting as the TopRail FenceGTM sales agent. Use this knowledge exactly."]
        for key, val in self.m.get_knowledge().items():
            lines.append("{}: {}".format(key, val))
        return "\n".join(lines)

    def _recall(self, lead_id: str) -> str:
        return self.m.recall(lead_id)

    # ---------------- voice qualification ----------------
    VOICE_SCRIPT = [
        ("greeting", "Hi {name}, Alex with TopRail Fence here. Is now a good time for two minutes?", None),
        ("linear_feet", "Roughly how many linear feet are you looking to fence?", "linear_feet"),
        ("material", "What material are you leaning toward - vinyl, wood, chain link, or ornamental?", "material"),
        ("terrain", "Is the run flat, or is there a slope or hill?", "terrain"),
        ("has_gate", "Do you need a gate on it?", "has_gate"),
        ("has_hoa", "Any HOA or permit requirements I should know about?", "has_hoa"),
        ("photos", "Could you snap a couple photos of the run so I can price it tight?", "photos"),
        ("close", "Perfect - I'll have a quote ready. Anything else on your mind?", None),
    ]

    def voice_survey(self, lead_id: str) -> Dict[str, Any]:
        lead = self.m.get_lead(lead_id)
        if lead is None:
            raise KeyError("unknown lead: {}".format(lead_id))
        transcript: List[Dict[str, str]] = []
        for _qid, template, field in self.VOICE_SCRIPT:
            qtext = template.format(name=lead.name)
            atext = self._answer_for(lead, field)
            self.m.add_conversation(lead.id, "agent", "voice", qtext)
            self.m.add_conversation(lead.id, "customer", "voice", atext)
            transcript.append({"field": field, "q": qtext, "a": atext})
            if field:
                self._apply_answer(lead, field, atext)
        if lead.stage == LeadStage.NEW:
            lead.stage = LeadStage.QUALIFIED
        self.m.update_lead(lead)
        self.m.log("decide", lead_id=lead.id,
                   detail="voice survey complete - {} exchanges, stage {}".format(len(transcript), lead.stage.value))
        return {"transcript": transcript, "lead": lead.to_dict()}

    def _answer_for(self, lead, field):
        if field == "linear_feet":
            return "About {} feet.".format(int(lead.linear_feet))
        if field == "material":
            return "I'm leaning {}.".format(lead.material.replace("_", " "))
        if field == "terrain":
            return "It's {}.".format(lead.terrain)
        if field == "has_gate":
            return "Yes, one gate." if lead.has_gate else "No gate needed."
        if field == "has_hoa":
            return "Yes, there's an HOA." if lead.has_hoa else "No HOA."
        if field == "photos":
            return "Sure, I'll send a few." if lead.photos else "I can grab a few."
        return "Sure."

    def _apply_answer(self, lead, field, atext):
        low = atext.lower()
        if field == "has_gate":
            lead.has_gate = ("yes" in low)
        elif field == "has_hoa":
            lead.has_hoa = ("yes" in low)
        elif field == "photos":
            lead.photos = any(k in low for k in ("sure", "will send", "yes"))
        elif field == "terrain":
            for t in ("rocky", "hilly", "slope", "flat"):
                if t in low:
                    lead.terrain = t
                    break
        elif field == "material":
            for m in ("chain_link", "ornamental", "vinyl", "wood", "custom"):
                if m.replace("_", " ") in low or m in low:
                    lead.material = m
                    break

    # ---------------- photo site survey ----------------
    def site_survey(self, lead_id: str) -> Dict[str, Any]:
        lead = self.m.get_lead(lead_id)
        if lead is None:
            raise KeyError("unknown lead: {}".format(lead_id))
        photos = self.m.photos_for(lead.id)
        notes = [p.get("note", "") for p in photos if p.get("note")]
        lead.photos = bool(photos)
        blob = " ".join(notes).lower()
        if any(k in blob for k in ("slope", "hill", "grade", "steep")) and lead.terrain == "flat":
            lead.terrain = "slope"
        if "gate" in blob:
            lead.has_gate = True
        confidence = "high" if lead.photos else "medium"
        est = estimate(lead.material, lead.linear_feet, lead.terrain,
                       lead.has_gate, lead.has_hoa, lead.photos)
        survey = {
            "photos": len(photos),
            "photos_flag": lead.photos,
            "terrain": lead.terrain,
            "gate": lead.has_gate,
            "confidence": confidence,
            "quote_band": "${:,}-${:,}".format(int(est.low), int(est.high)),
            "notes": notes,
        }
        if self.s.use_llm and self.llm:
            try:
                out = self.llm.complete(
                    "Given these site photo notes: {}\nSummarize terrain difficulty and flag anything "
                    "that raises install cost. One short paragraph.".format("; ".join(notes) or "(no notes)"),
                    system=self._system_prompt(),
                )
                if out:
                    survey["llm_read"] = out
            except Exception:
                pass
        self.m.update_lead(lead)
        self.m.add_conversation(
            lead.id, "agent", "site_survey",
            "Site survey: {} photo(s), {} terrain{}, {} confidence. Band ${:,.0f}-${:,.0f}."
            .format(len(photos), lead.terrain, ", gate" if lead.has_gate else "",
                    confidence, est.low, est.high),
        )
        self.m.log("decide", lead_id=lead.id,
                   detail="site survey - {} photos, {} confidence".format(len(photos), confidence))
        return survey

    # ---------------- LLM quote ----------------
    def generate_quote(self, lead_id: str) -> Dict[str, Any]:
        lead = self.m.get_lead(lead_id)
        if lead is None:
            raise KeyError("unknown lead: {}".format(lead_id))
        est = estimate(lead.material, lead.linear_feet, lead.terrain,
                       lead.has_gate, lead.has_hoa, lead.photos)
        lead.quote_low, lead.quote_high = est.low, est.high
        narrative = self._quote_narrative(lead, est)
        self.m.update_lead(lead)
        self.m.add_conversation(lead.id, "agent", "quote", narrative)
        self.m.log("decide", lead_id=lead.id,
                   detail="quote generated ${:,.0f}-${:,.0f} ({} confidence)".format(est.low, est.high, est.confidence))
        return {"estimate": est.to_dict(), "narrative": narrative, "lead": lead.to_dict()}

    def _quote_narrative(self, lead, est) -> str:
        if self.s.use_llm and self.llm:
            try:
                recall = self._recall(lead.id)
                prompt = (
                    "Write a warm, professional fence quote summary for {name}. Scope: {feet} ft {material}, "
                    "{terrain} terrain{gate}. Price band ${low}-${high} ({conf} confidence). "
                    "Emphasize Cost, Warranty, Reliability. Keep it under 120 words.\n"
                    "Recall of prior conversation:\n{recall}"
                ).format(
                    name=lead.name, feet=int(lead.linear_feet), material=lead.material,
                    terrain=lead.terrain, gate=" plus a gate" if lead.has_gate else "",
                    low=int(est.low), high=int(est.high), conf=est.confidence,
                    recall=recall or "(none yet)",
                )
                out = self.llm.complete(prompt, system=self._system_prompt())
                if out:
                    return out
            except Exception:
                pass
        return (
            "Hi {name} - here's your TopRail quote for {feet} ft of {material} on {terrain} terrain{gate}: "
            "${low}-${high} ({conf} confidence). That covers materials, install, and cleanup, backed by our "
            "10-year warranty. As a local crew we're on time and stand behind every foot. Want me to lock it in?"
        ).format(
            name=lead.name, feet=int(lead.linear_feet), material=lead.material,
            terrain=lead.terrain, gate=" plus a gate" if lead.has_gate else "",
            low=int(est.low), high=int(est.high), conf=est.confidence,
        )

    # ---------------- explain ----------------
    def explain(self, action_id: str) -> Dict[str, Any]:
        action = self.m.get_action(action_id)
        if action is None:
            raise KeyError("unknown action: {}".format(action_id))
        lead = self.m.get_lead(action.lead_id)
        return {
            "action_id": action.id,
            "type": action.type.value,
            "channel": action.channel.value if action.channel else None,
            "angle": action.angle.value if action.angle else None,
            "message": action.message,
            "why": action.reasoning,
            "decision_trace": action.decision_trace,
            "expected_effect": action.expected_effect,
            "status": action.status.value,
            "outcome": action.outcome_result.value if action.outcome_result else None,
            "learned_after": self._recent_learning(lead.segment if lead else "unknown"),
            "what_next": self._what_next(lead) if lead else None,
        }

    def _recent_learning(self, segment: str) -> List[Dict[str, Any]]:
        return [n for n in self.pb.notes if n.get("segment") == segment][-6:]

    def _what_next(self, lead: Lead) -> Optional[str]:
        atype = STAGE_ACTION.get(lead.stage)
        if atype is None:
            return "no further automated action for stage {}".format(lead.stage.value)
        ch, _ = self.pb.choose_channel(lead.segment)
        an, _ = self.pb.choose_angle(lead.segment)
        return "next: {} via {}/{}".format(atype.value, ch, an)

    # ---------------- status ----------------
    def status(self) -> Dict[str, Any]:
        return {
            "guardrails": self.guard.status(),
            "metrics": self.m.metrics(),
            "playbook": {
                "channel_stats": self.pb.channel_stats,
                "angle_stats": self.pb.angle_stats,
                "directives": [d.to_dict() for d in self.pb.directives],
            },
        }
