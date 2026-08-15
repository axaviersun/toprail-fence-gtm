import pytest

from fence_gtm.pricing import estimate, PricingError, GATE_FEE, HOA_FEE


def test_basic_estimate_flat_vinyl():
    e = estimate("vinyl", 100, terrain="flat")
    # (34 + 14) * 1.0 * 100 = 4800
    assert e.subtotal == 4800.0
    assert e.gate_fee == 0.0
    assert e.hoa_fee == 0.0
    assert e.low < 4800 < e.high


def test_photos_narrow_the_band():
    e_no = estimate("vinyl", 100, photos=False)
    e_yes = estimate("vinyl", 100, photos=True)
    width_no = e_no.high - e_no.low
    width_yes = e_yes.high - e_yes.low
    assert width_yes < width_no
    assert e_yes.confidence == "high"
    assert e_no.confidence == "medium"


def test_terrain_factor_increases_price():
    flat = estimate("wood", 100, terrain="flat")
    slope = estimate("wood", 100, terrain="slope")
    hilly = estimate("wood", 100, terrain="hilly")
    assert flat.unit_price < slope.unit_price < hilly.unit_price


def test_gate_and_hoa_fees():
    e = estimate("chain_link", 80, has_gate=True, has_hoa=True)
    assert e.gate_fee == GATE_FEE
    assert e.hoa_fee == HOA_FEE
    base = estimate("chain_link", 80)
    assert e.subtotal == base.subtotal  # fees are additive, not in subtotal


def test_unknown_material_raises():
    with pytest.raises(PricingError):
        estimate("marble", 100)


def test_unknown_terrain_raises():
    with pytest.raises(PricingError):
        estimate("vinyl", 100, terrain="lunar")


def test_minimum_linear_feet_enforced():
    with pytest.raises(PricingError):
        estimate("vinyl", 5)
