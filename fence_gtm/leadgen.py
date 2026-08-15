"""Lead-gen agent.

Uses the local LLM to parse a webpage (or pasted HTML) and extract structured
fence leads, then stores them in the shared SQLite DB for the sales agent to
pull. Falls back to a deterministic regex extractor when the LLM is off or
unreachable, so the loop always works offline.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .config import Settings
from .memory import Memory
from .models import Lead, LeadStage
from .integrations.llm import LLM

EXTRACT_SYSTEM = (
    "You are a precise data extractor for a fencing company. "
    "Return ONLY a JSON array. Each item is an object with keys: "
    "name, phone, email, location, material, terrain, budget_band, "
    "has_gate, linear_feet. Use null when a field is not present. "
    "material in [vinyl, wood, chain_link, ornamental, custom]; "
    "terrain in [flat, slope, hilly, rocky]; budget_band in [low, mid, high]."
)

EXTRACT_PROMPT = """Extract every fence-job lead from the page below.
A lead is a person/business asking for a fence (material, size, location, contact).
Ignore navigation, ads, and non-fence content.

PAGE:
{page}
"""

_MAT_WORDS = {
    "vinyl": "vinyl", "pvc": "vinyl",
    "wood": "wood", "cedar": "wood",
    "chain link": "chain_link", "chainlink": "chain_link", "chain-link": "chain_link",
    "ornamental": "ornamental", "aluminum": "ornamental", "wrought iron": "ornamental",
    "custom": "custom",
}
_TER_WORDS = {"slope": "slope", "sloped": "slope", "hill": "hilly", "hilly": "hilly",
             "rocky": "rocky", "flat": "flat"}
_BUD_WORDS = {"low": "low", "budget": "low", "cheap": "low",
              "mid": "mid", "medium": "mid",
              "high": "high", "premium": "high"}

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_PHONE = re.compile(r"(\+?1?[\s.\-]?)?(\(?\d{3}\)?[\s.\-]?)\d{4}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_FEET = re.compile(r"(\d{2,4})\s*(?:ft|feet|linear feet)", re.I)


def _clean(text: str) -> str:
    text = _TAG.sub(" ", text)
    return _WS.sub(" ", text).strip()


class LeadGenAgent:
    def __init__(self, memory: Memory, settings: Optional[Settings] = None,
                 llm: Optional[LLM] = None) -> None:
        self.m = memory
        self.s = settings or Settings()
        self.llm = llm or LLM(self.s)

    # ---------------- public ----------------
    def parse_page(self, html: str, source: str = "webpage") -> List[Lead]:
        page_text = _clean(html)
        raw = self._extract_llm(page_text) or self._extract_regex(page_text)
        leads = []
        seen = set()
        for item in raw:
            lead = self._to_lead(item, source)
            key = (lead.phone or "") + "|" + (lead.email or "").lower() + "|" + (lead.name or "").lower()
            if key in seen:
                continue
            seen.add(key)
            lead.stage = LeadStage.NEW
            self.m.add_lead(lead)
            self.m.add_conversation(lead.id, "agent", "leadgen",
                                    "Lead captured from {} by lead-gen agent.".format(source))
            leads.append(lead)
        self.m.log("signal", detail="lead-gen captured {} lead(s) from {}".format(len(leads), source),
                   payload={"source": source})
        return leads

    # ---------------- extractors ----------------
    def _extract_llm(self, page_text: str) -> Optional[List[Dict[str, Any]]]:
        if not (self.s.use_llm and self.llm):
            return None
        import json
        try:
            out = self.llm.complete(EXTRACT_PROMPT.format(page=page_text[:6000]),
                                    system=EXTRACT_SYSTEM)
            if not out:
                return None
            out = out.strip()
            # tolerate a surrounding fence or prose
            start = out.find("[")
            end = out.rfind("]")
            if start == -1 or end == -1 or end < start:
                return None
            data = json.loads(out[start:end + 1])
            if isinstance(data, dict):
                data = [data]
            return [d for d in data if isinstance(d, dict)]
        except Exception:
            return None

    def _extract_regex(self, page_text: str, raw_html: str = "") -> List[Dict[str, Any]]:
        # Preferred: if the source has headings, each heading delimits one lead.
        if raw_html and re.search(r"<h[1-6]\b", raw_html, re.I):
            leads: List[Dict[str, Any]] = []
            for block in re.split(r"<h[1-6]\b[^>]*>", raw_html, flags=re.I):
                lead = self._fields_from_block(block)
                if lead:
                    leads.append(lead)
            if leads:
                return leads
        # Fallback: anchor each lead on a phone (preferred) or email and read a
        # bounded window so fields stay with the right person.
        anchors = [(m.start(), m.end()) for m in _PHONE.finditer(page_text)]
        if not anchors:
            anchors = [(m.start(), m.end()) for m in _EMAIL.finditer(page_text)]
        leads = []
        for i, (s, e) in enumerate(anchors):
            lo = anchors[i - 1][1] if i > 0 else max(0, s - 200)
            hi = anchors[i + 1][0] if i + 1 < len(anchors) else min(len(page_text), e + 240)
            window = page_text[lo:hi]
            lead = self._fields_from_block(window)
            if lead:
                leads.append(lead)
        return leads

    def _fields_from_block(self, block: str) -> Optional[Dict[str, Any]]:
        text = _clean(block)
        if not text:
            return None
        low = text.lower()
        if "fence" not in low and not any(
            m in low for m in ("vinyl", "wood", "chain", "ornamental", "aluminum", "fencing")
        ):
            return None
        name = None
        nm = re.search(
            r"(?:name|contact)\s*[:\-]\s*([A-Z][A-Za-z.\-]+(?:\s+[A-Z][A-Za-z.\-]+){0,3})",
            text,
        )
        if nm:
            name = nm.group(1).strip()
        if not name:
            nm2 = re.search(r"([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,2})", text)
            if nm2:
                name = nm2.group(1).strip()
        pm = _PHONE.search(text)
        em = _EMAIL.search(text)
        if not (name or pm or em):
            return None
        feet_m = _FEET.search(text)
        material = next((v for w, v in _MAT_WORDS.items() if w in low), None)
        terrain = next((v for w, v in _TER_WORDS.items() if w in low), None)
        budget = next((v for w, v in _BUD_WORDS.items() if w in low), None)
        loc_m = re.search(r"(?:location|city)\s*[:\-]\s*([A-Za-z .,]{3,30})", text)
        return {
            "name": name,
            "phone": pm.group(0).strip() if pm else None,
            "email": em.group(0) if em else None,
            "location": loc_m.group(1).strip() if loc_m else None,
            "material": material or "vinyl",
            "terrain": terrain or "flat",
            "budget_band": budget or "mid",
            "has_gate": "gate" in low,
            "linear_feet": float(feet_m.group(1)) if feet_m else 120.0,
        }

    def _to_lead(self, item: Dict[str, Any], source: str) -> Lead:
        def pick(*keys):
            for k in keys:
                if item.get(k) not in (None, ""):
                    return item.get(k)
            return None

        name = pick("name", "contact", "who") or "Prospect"
        material = str(pick("material") or "vinyl")
        material = _MAT_WORDS.get(material.lower(), material.lower().replace(" ", "_"))
        terrain = str(pick("terrain") or "flat")
        terrain = _TER_WORDS.get(terrain.lower(), terrain.lower())
        budget = str(pick("budget_band", "budget") or "mid")
        budget = _BUD_WORDS.get(budget.lower(), budget.lower())
        try:
            feet = float(pick("linear_feet", "feet", "size") or 120.0)
        except (TypeError, ValueError):
            feet = 120.0
        gate = bool(pick("has_gate", "gate"))
        return Lead(
            name=str(name),
            phone=pick("phone"),
            email=pick("email"),
            location=pick("location"),
            material=material,
            terrain=terrain,
            budget_band=budget,
            has_gate=gate,
            linear_feet=max(30.0, feet),
            source=source,
        )


SAMPLE_PAGE = """
<html><body>
<h1>Ridgeline Home Services - Fence Requests</h1>
<div>
  <h3>Maria Alvarez</h3>
  <p>Fence request: 150 ft vinyl fence, sloped backyard, need a gate.</p>
  <p>Name: Maria Alvarez</p>
  <p>Phone: (555) 014-2231</p>
  <p>Email: maria.alvarez@example.com</p>
  <p>Location: Ridgeline, CO</p>
  <p>Budget: mid</p>
</div>
<div>
  <h3>Devon Park</h3>
  <p>Looking for a wood fence, about 200 ft, flat yard, no gate.</p>
  <p>Name: Devon Park</p>
  <p>Phone: (555) 019-8842</p>
  <p>Email: devon.park@example.com</p>
  <p>Location: Evergreen, CO</p>
  <p>Budget: low</p>
</div>
<div>
  <h3>Chen Family</h3>
  <p>Want ornamental aluminum fence, 90 ft, hilly lot, double gate, HOA approved.</p>
  <p>Name: Chen Family</p>
  <p>Phone: (555) 012-7788</p>
  <p>Email: chen.family@example.com</p>
  <p>Location: Golden, CO</p>
  <p>Budget: high</p>
</div>
</body></html>
"""
