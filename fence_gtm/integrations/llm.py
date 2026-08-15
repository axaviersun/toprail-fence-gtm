"""Local LLM bridge (LM Studio, OpenAI-compatible).

Optional. The GTM loop is deterministic and template-driven so it always works
offline; this bridge only enriches message copy when USE_LLM=1 and the local
model is reachable. Every call degrades gracefully to the template.
"""
from __future__ import annotations

from typing import Optional

import requests

from ..config import Settings
from ..models import Lead, ActionType, Angle


class LLM:
    def __init__(self, settings: Settings) -> None:
        self.s = settings

    def available(self) -> bool:
        try:
            r = requests.get(self.s.llm_base_url.rstrip("/") + "/models", timeout=2)
            return r.status_code == 200
        except Exception:
            return False

    def complete(self, prompt: str, system: Optional[str] = None) -> Optional[str]:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {
            "model": self.s.llm_model,
            "messages": messages,
            "temperature": 0.4,
            "max_tokens": 220,
        }
        try:
            r = requests.post(
                self.s.llm_base_url.rstrip("/") + "/chat/completions",
                json=payload,
                timeout=self.s.llm_timeout,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        except Exception:
            return None

    def personalize(self, lead: Lead, atype: ActionType, angle: Angle, template: str) -> str:
        if not self.s.use_llm:
            return template
        prompt = (
            "You are Alex, a senior fence sales partner at TopRail. Rewrite the "
            "outreach below to sound natural and specific to this customer. Keep it "
            "under 60 words. No em-dashes. Customer: {name}, {feet} ft of {material}, "
            "{terrain} terrain. Action: {atype}. Emphasis: {angle}.\n\nDraft:\n{text}"
        ).format(
            name=lead.name,
            feet=int(lead.linear_feet),
            material=lead.material,
            terrain=lead.terrain,
            atype=atype.value,
            angle=angle.value if angle else "general",
            text=template,
        )
        out = self.complete(prompt)
        if out and len(out) > 10:
            return out
        return template
