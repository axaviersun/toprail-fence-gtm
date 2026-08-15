"""Fencing pricing engine. Pure functions -> trivially unit-testable.

The price band widens when site photos are missing (lower confidence).
"""
from __future__ import annotations

from typing import Dict
from .models import Estimate

MATERIALS: Dict[str, Dict[str, float]] = {
    "vinyl": {"base_per_ft": 34.0, "install_per_ft": 14.0},
    "wood": {"base_per_ft": 24.0, "install_per_ft": 16.0},
    "chain_link": {"base_per_ft": 12.0, "install_per_ft": 8.0},
    "ornamental": {"base_per_ft": 55.0, "install_per_ft": 22.0},
    "custom": {"base_per_ft": 60.0, "install_per_ft": 25.0},
}

TERRAIN_FACTORS: Dict[str, float] = {
    "flat": 1.0,
    "slope": 1.25,
    "hilly": 1.45,
    "rocky": 1.6,
}

GATE_FEE = 850.0
HOA_FEE = 250.0
MIN_LINEAR_FEET = 30.0


class PricingError(ValueError):
    pass


def estimate(
    material: str,
    linear_feet: float,
    terrain: str = "flat",
    has_gate: bool = False,
    has_hoa: bool = False,
    photos: bool = False,
) -> Estimate:
    if material not in MATERIALS:
        raise PricingError("unknown material: {}".format(material))
    if terrain not in TERRAIN_FACTORS:
        raise PricingError("unknown terrain: {}".format(terrain))
    if linear_feet < MIN_LINEAR_FEET:
        raise PricingError("linear_feet below minimum {}".format(MIN_LINEAR_FEET))

    m = MATERIALS[material]
    unit = (m["base_per_ft"] + m["install_per_ft"]) * TERRAIN_FACTORS[terrain]
    subtotal = unit * linear_feet
    gate_fee = GATE_FEE if has_gate else 0.0
    hoa_fee = HOA_FEE if has_hoa else 0.0
    total = subtotal + gate_fee + hoa_fee

    band = 0.10 if photos else 0.25
    low = round(total * (1 - band), 2)
    high = round(total * (1 + band), 2)
    confidence = "high" if photos else "medium"

    assumptions = [
        "material={}".format(material),
        "terrain={} (x{})".format(terrain, TERRAIN_FACTORS[terrain]),
        "linear_feet={}".format(linear_feet),
        "gate={}".format("yes" if has_gate else "no"),
        "hoa={}".format("yes" if has_hoa else "no"),
        "site_photos={}{}".format("yes" if photos else "no", "" if photos else " (band widened)"),
    ]
    return Estimate(
        material=material,
        linear_feet=float(linear_feet),
        terrain=terrain,
        unit_price=round(unit, 2),
        subtotal=round(subtotal, 2),
        gate_fee=gate_fee,
        hoa_fee=hoa_fee,
        low=low,
        high=high,
        confidence=confidence,
        assumptions=assumptions,
    )
