"""Environment-driven settings. No hardcoded secrets; sane defaults for the demo."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Set


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return int(default)


def _s(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    # Autonomy graduation: agent stays in Propose mode (every customer touch
    # needs a human ack) until overall success rate >= threshold AND at least
    # min_samples outcomes have been recorded.
    autonomy_threshold: float = 0.80
    min_samples_for_autopilot: int = 5

    # Sensitive / irreversible / high-cost actions ALWAYS require approval,
    # even in Autopilot.
    always_gated_types: Set[str] = field(
        default_factory=lambda: {"close", "contract", "deposit"}
    )

    # Caps that apply even in Autopilot.
    max_outbound_per_lead_per_day: int = 3
    max_outbound_per_hour: int = 10
    max_sim_budget: float = 1000.0
    cost_per_outbound: float = 1.0

    # Local LLM (LM Studio, OpenAI-compatible). Optional - templates are the
    # deterministic fallback so the loop always works offline.
    llm_base_url: str = "http://localhost:1234/v1"
    llm_model: str = "qwen/qwen3.8-27b"
    llm_timeout: float = 30.0
    use_llm: bool = False

    data_dir: str = "data"


def load_settings() -> Settings:
    return Settings(
        autonomy_threshold=_f("AUTONOMY_THRESHOLD", 0.80),
        min_samples_for_autopilot=_i("MIN_SAMPLES_FOR_AUTOPILOT", 5),
        always_gated_types={
            t.strip()
            for t in _s("ALWAYS_GATED_TYPES", "close,contract,deposit").split(",")
            if t.strip()
        },
        max_outbound_per_lead_per_day=_i("MAX_OUTBOUND_PER_LEAD_PER_DAY", 3),
        max_outbound_per_hour=_i("MAX_OUTBOUND_PER_HOUR", 10),
        max_sim_budget=_f("MAX_SIM_BUDGET", 1000.0),
        cost_per_outbound=_f("COST_PER_OUTBOUND", 1.0),
        llm_base_url=_s("LLM_BASE_URL", "http://localhost:1234/v1"),
        llm_model=_s("LLM_MODEL", "qwen/qwen3.8-27b"),
        llm_timeout=_f("LLM_TIMEOUT", 30.0),
        use_llm=os.environ.get("USE_LLM", "0") in ("1", "true", "True"),
        data_dir=_s("DATA_DIR", "data"),
    )
