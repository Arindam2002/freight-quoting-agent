"""chargeable_weight: the volume-weight arithmetic in code. No API calls."""

import json

import pytest

from quoting.agent.step import CONTEXTS
from quoting.agent.weight import handle_chargeable_weight
from quoting.cases.generate import air_revision


def weigh(packages, gross_kg, divisor=6000):
    output, is_error = handle_chargeable_weight(
        {"packages": packages, "gross_kg": gross_kg, "divisor": divisor})
    return json.loads(output), is_error


def carton(count, length, width, height):
    return {"count": count, "length_cm": length, "width_cm": width, "height_cm": height}


@pytest.mark.parametrize("seed", [7, 8, 9, 10, 11])
def test_matches_the_generated_answer(seed):
    case = air_revision(seed)
    ship = case["answer"]["shipment"]
    r, is_error = weigh([carton(ship["pieces"], *ship["dims_cm"])], ship["gross_weight_kg"])
    assert not is_error
    assert r["chargeable_kg"] == case["answer"]["chargeable_kg"]


def test_volume_wins_and_rounds_up_to_a_whole_kg():
    # 5 × 60×50×40 = 600,000 cm³ ÷ 6000 = 100 kg; 10 × 30×30×31 = 279,000 → 46.5 kg; 146.5 → 147
    r, _ = weigh([carton(5, 60, 50, 40), carton(10, 30, 30, 31)], 90)
    assert r["volume_kg"] == 146.5
    assert r["chargeable_kg"] == 147
    assert "volume weight)" in r["working"][-1]


def test_gross_wins():
    # The pieces count once: 7 × 40×50×30 = 420,000 cm³ → 70 kg, under the 112 kg gross.
    r, _ = weigh([carton(7, 40, 50, 30)], 112)
    assert (r["volume_kg"], r["chargeable_kg"]) == (70.0, 112)
    assert r["working"][0] == "7 × 40×50×30 cm = 420,000 cm³"
    assert "gross weight)" in r["working"][-1]


def test_courier_divisor():
    r, _ = weigh([carton(2, 50, 50, 50)], 10, divisor=5000)     # 250,000 ÷ 5000 = 50 kg
    assert r["chargeable_kg"] == 50


def test_float_noise_does_not_add_a_kg():
    # 0.1 * 3 * 100 is 30.000000000000004 in floating point, so the volume comes out a hair over 50 kg.
    r, _ = weigh([carton(1, 0.1 * 3 * 100, 100, 100)], 1)
    assert r["chargeable_kg"] == 50


def test_bad_input_is_an_error_the_model_can_fix():
    r, is_error = weigh([carton(0, 40, -1, 30)], 0, divisor=0)
    assert is_error
    assert len(r["problems"]) == 4          # count, sides, gross, divisor
    r, is_error = weigh([], 10)
    assert is_error and "packages" in r["problems"][0]


@pytest.mark.parametrize("context", list(CONTEXTS))
def test_offered_in_both_modes(context):
    _, tools = CONTEXTS[context]
    assert "chargeable_weight" in [t["name"] for t in tools]
