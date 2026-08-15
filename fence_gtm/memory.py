"""Durable state backed by the shared local SQLite store.

Keeps the exact public API the agent / API / tests rely on (in-memory caches of
Lead / Action / ActivityEvent plus the Playbook) while write-through-persisting
to SQLite so everything survives restarts and is shared with the lead-gen agent.
polars still powers the measure step.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from .models import Lead, Action, ActivityEvent
from .playbook import Playbook
from .db import Store


class Memory:
    def __init__(self, data_dir: str = "data") -> None:
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.db_path = os.path.join(data_dir, "fencegtm.sqlite")
        self.store = Store(self.db_path)
        self.leads: Dict[str, Lead] = {}
        self.actions: Dict[str, Action] = {}
        self.activity: List[ActivityEvent] = []
        self.playbook = Playbook()
        self._load()

    # ---------------- load from sqlite ----------------
    def _load(self) -> None:
        for row in self.store.all_leads():
            lead = Lead.from_dict(row)
            self.leads[lead.id] = lead
        for row in self.store.all_actions():
            action = Action.from_dict(row)
            self.actions[action.id] = action
        self.activity = [
            ActivityEvent.from_dict(r) for r in reversed(self.store.recent_activity(100000))
        ]
        self.playbook = Playbook.from_dict(self.store.load_playbook())

    # ---------------- write-through ----------------
    def _dump(self) -> None:
        for lead in self.leads.values():
            self.store.upsert_lead(lead.to_dict())
        for action in self.actions.values():
            self.store.upsert_action(action.to_dict())
        self.store.save_playbook(self.playbook.to_dict())

    # ---------------- leads ----------------
    def add_lead(self, lead: Lead) -> Lead:
        self.leads[lead.id] = lead
        self._dump()
        return lead

    def update_lead(self, lead: Lead) -> Lead:
        self.leads[lead.id] = lead
        self._dump()
        return lead

    def get_lead(self, lead_id: str) -> Optional[Lead]:
        return self.leads.get(lead_id)

    # ---------------- actions ----------------
    def add_action(self, action: Action) -> Action:
        self.actions[action.id] = action
        self._dump()
        return action

    def persist_action(self, action: Action) -> Action:
        self.actions[action.id] = action
        self._dump()
        return action

    def get_action(self, action_id: str) -> Optional[Action]:
        return self.actions.get(action_id)

    def actions_for_lead(self, lead_id: str) -> List[Action]:
        return [a for a in self.actions.values() if a.lead_id == lead_id]

    # ---------------- activity ----------------
    def log(
        self,
        kind: str,
        actor: str = "agent",
        lead_id: Optional[str] = None,
        action_id: Optional[str] = None,
        detail: str = "",
        payload: Optional[Dict] = None,
    ) -> ActivityEvent:
        ev = ActivityEvent(
            actor=actor,
            kind=kind,
            lead_id=lead_id,
            action_id=action_id,
            detail=detail,
            payload=payload or {},
        )
        self.activity.append(ev)
        self.store.add_activity(ev.to_dict())
        self._dump()
        return ev

    # ---------------- conversations (cross-session memory) ----------------
    def add_conversation(self, lead_id: str, role: str, kind: str, text: str) -> None:
        self.store.add_conversation(lead_id, role, kind, text)

    def conversations_for(self, lead_id: str, limit: int = 50) -> List[Dict]:
        return self.store.conversations_for(lead_id, limit)

    def recall(self, lead_id: str, limit: int = 8) -> str:
        """Return recent turns as a compact transcript string for prompt context."""
        rows = self.store.conversations_for(lead_id, limit)
        if not rows:
            return ""
        lines = ["{}: {}".format(r["role"], r["text"]) for r in rows]
        return "\n".join(lines)

    # ---------------- knowledge (editable LLM knowledge) ----------------
    def set_knowledge(self, key: str, value: str) -> None:
        self.store.set_knowledge(key, value)

    def get_knowledge(self) -> Dict[str, str]:
        return self.store.get_knowledge()

    def set_knowledge_bulk(self, mapping: Dict[str, str]) -> None:
        for k, v in mapping.items():
            self.store.set_knowledge(str(k), str(v))

    def delete_knowledge(self, key: str) -> None:
        self.store.delete_knowledge(key)

    # ---------------- photos (site survey) ----------------
    def add_photo(self, photo: Dict) -> None:
        self.store.add_photo(photo)

    def photos_for(self, lead_id: str) -> List[Dict]:
        return self.store.photos_for(lead_id)

    # ---------------- playbook helpers ----------------
    def clear_directives(self, segment: Optional[str] = None) -> None:
        self.playbook.directives = []
        self.store.clear_directives(segment)
        self._dump()

    # ---------------- measure (polars) ----------------
    def metrics(self) -> Dict:
        import polars as pl

        from .models import SUCCESS_RESULTS

        rows = []
        for a in self.actions.values():
            if a.outcome_result is None:
                continue
            rows.append(
                {
                    "action_id": a.id,
                    "lead_id": a.lead_id,
                    "type": a.type.value,
                    "channel": a.channel.value if a.channel else None,
                    "angle": a.angle.value if a.angle else None,
                    "result": a.outcome_result.value,
                    "success": a.outcome_result in SUCCESS_RESULTS,
                }
            )
        if not rows:
            return {"n": 0, "successes": 0, "success_rate": 0.0, "by_channel": []}
        df = pl.DataFrame(rows)
        n = df.height
        successes = int(df.filter(pl.col("success")).height)
        by_channel = (
            df.group_by("channel")
            .agg([pl.count().alias("n"), pl.col("success").sum().alias("successes")])
            .sort("n", descending=True)
            .to_dicts()
        )
        return {
            "n": n,
            "successes": successes,
            "success_rate": round(successes / n, 4) if n else 0.0,
            "by_channel": by_channel,
        }

    # ---------------- lifecycle ----------------
    def reset(self) -> None:
        self.store.reset()
        self.leads = {}
        self.actions = {}
        self.activity = []
        self.playbook = Playbook()

    def close(self) -> None:
        self.store.close()
