"""FastAPI surface for the FenceGTM agent.

One shared agent instance per process. All mutations go through the same
permissioned core the CLI demo uses, so the dashboard and the CLI never drift.
"""
from __future__ import annotations

import os
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .config import Settings
from .memory import Memory
from .models import ActionStatus
from .agents.gtm_agent import GtmAgent

_STATIC = os.path.join(os.path.dirname(__file__), "static", "dashboard.html")


class LeadIn(BaseModel):
    name: str
    property_type: str = "residential"
    linear_feet: float = 120.0
    material: str = "vinyl"
    terrain: str = "flat"
    budget_band: str = "mid"
    has_hoa: bool = False
    has_gate: bool = False
    photos: bool = False
    objection: Optional[str] = None
    source: str = "webform"


class RationaleIn(BaseModel):
    rationale: str = ""


class EditIn(BaseModel):
    channel: Optional[str] = None
    angle: Optional[str] = None
    message: Optional[str] = None


class OutcomeIn(BaseModel):
    result: str  # conversion | meeting | reply | rejection | no_reply | unsubscribe
    detail: str = ""


def create_app(data_dir: Optional[str] = None) -> FastAPI:
    data_dir = data_dir or os.path.join("data", "api")
    memory = Memory(data_dir)
    settings = Settings(data_dir=data_dir)
    agent = GtmAgent(memory, settings)

    app = FastAPI(title="TopRail FenceGTM", version="0.1.0")
    app.state.agent = agent

    # ---------------- pages ----------------
    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        if not os.path.exists(_STATIC):
            raise HTTPException(500, "dashboard.html missing")
        return FileResponse(_STATIC)

    # ---------------- status ----------------
    @app.get("/api/status")
    def status() -> JSONResponse:
        st = agent.guard.status()
        return JSONResponse({
            "mode": st["mode"],
            "success_rate": st["success_rate"],
            "total_outcomes": st["total_outcomes"],
            "threshold": st["threshold"],
            "min_samples": st["min_samples"],
            "always_gated": st["always_gated"],
            "spent": st["spent"],
            "budget": st["budget"],
            "paused": st["paused"],
            "metrics": agent.m.metrics(),
            "proposed": [a.to_dict() for a in agent.m.actions.values()
                         if a.status == ActionStatus.PROPOSED],
        })

    # ---------------- leads ----------------
    @app.get("/api/leads")
    def list_leads():
        return [l.to_dict() for l in agent.m.leads.values()]

    @app.post("/api/leads")
    def create_lead(body: LeadIn):
        lead = agent.ingest_lead(body.dict())
        return lead.to_dict()

    @app.get("/api/leads/{lead_id}")
    def get_lead(lead_id: str):
        lead = agent.m.get_lead(lead_id)
        if not lead:
            raise HTTPException(404, "lead not found")
        return lead.to_dict()

    @app.post("/api/leads/{lead_id}/next-action")
    def next_action(lead_id: str):
        try:
            action, decision = agent.next_action(lead_id)
        except (KeyError, ValueError) as exc:
            raise HTTPException(400, str(exc))
        return {
            "action": action.to_dict(),
            "decision": {
                "requires_approval": decision.requires_approval,
                "reason": decision.reason,
                "mode": decision.mode,
            },
        }

    # ---------------- actions ----------------
    @app.get("/api/actions")
    def list_actions():
        return [a.to_dict() for a in agent.m.actions.values()]

    @app.get("/api/actions/{action_id}")
    def get_action(action_id: str):
        action = agent.m.get_action(action_id)
        if not action:
            raise HTTPException(404, "action not found")
        return {
            "action": action.to_dict(),
            "explain": agent.explain(action_id),
        }

    @app.post("/api/actions/{action_id}/approve")
    def approve(action_id: str):
        try:
            action = agent.approve(action_id)
        except KeyError:
            raise HTTPException(404, "action not found")
        return action.to_dict()

    @app.post("/api/actions/{action_id}/reject")
    def reject(action_id: str, body: RationaleIn):
        try:
            learned = agent.reject(action_id, body.rationale)
            action = agent.m.get_action(action_id)
        except KeyError:
            raise HTTPException(404, "action not found")
        return {"action": action.to_dict(), "learned": learned}

    @app.post("/api/actions/{action_id}/edit")
    def edit(action_id: str, body: EditIn):
        try:
            learned = agent.edit(action_id, body.dict(exclude_none=True))
            action = agent.m.get_action(action_id)
        except KeyError:
            raise HTTPException(404, "action not found")
        return {"action": action.to_dict(), "learned": learned}

    @app.post("/api/actions/{action_id}/outcome")
    def outcome(action_id: str, body: OutcomeIn):
        try:
            res = agent.record_outcome(action_id, body.result, body.detail)
        except (KeyError, ValueError) as exc:
            raise HTTPException(400, str(exc))
        return res

    # ---------------- observe ----------------
    @app.get("/api/activity")
    def activity(limit: int = 50):
        rows = agent.m.activity[-limit:]
        return [e.to_dict() for e in reversed(rows)]

    @app.get("/api/playbook")
    def playbook():
        return agent.status()["playbook"]

    @app.get("/api/explain/{action_id}")
    def explain(action_id: str):
        try:
            return agent.explain(action_id)
        except KeyError:
            raise HTTPException(404, "action not found")

    # ---------------- controls ----------------
    @app.post("/api/pause")
    def pause():
        agent.guard.paused = True
        agent.m.log("autonomy", detail="agent PAUSED by operator")
        return {"paused": True, "mode": agent.guard.current_mode()}

    @app.post("/api/resume")
    def resume():
        agent.guard.paused = False
        agent.m.log("autonomy", detail="agent RESUMED by operator")
        return {"paused": False, "mode": agent.guard.current_mode()}

    @app.post("/api/reset")
    def reset():
        agent.m.reset()
        return {"reset": True, "mode": agent.guard.current_mode()}

    return app


def _default_app() -> FastAPI:
    return create_app()


app = _default_app()
