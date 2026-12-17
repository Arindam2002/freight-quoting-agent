"""chargeable_weight: the volume-weight arithmetic, done in code.

The model decides what goes in (which cartons, which divisor); code multiplies. On the step 9
grid, Sonnet's only two misses were this sum with the piece count multiplied in twice.
"""

from __future__ import annotations

import json
import math

CHARGEABLE_WEIGHT = {
    "name": "chargeable_weight",
    "description": (
        "Work out chargeable weight: the greater of gross weight and volume weight (total cm³ "
        "divided by the divisor), rounded up to a whole kg. Give each carton size once with how "
        "many cartons have it. Returns the working so you can check it."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "packages": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "count": {"type": "integer", "description": "cartons of this size"},
                        "length_cm": {"type": "number"},
                        "width_cm": {"type": "number"},
                        "height_cm": {"type": "number"},
                    },
                    "required": ["count", "length_cm", "width_cm", "height_cm"],
                },
            },
            "gross_kg": {"type": "number", "description": "total gross weight of the shipment"},
            "divisor": {"type": "number", "description": "6000 air, 5000 courier/express, "
                                                         "or the divisor the supplier's offer states"},
        },
        "required": ["packages", "gross_kg", "divisor"],
    },
}

SIDES = ("length_cm", "width_cm", "height_cm")


def handle_chargeable_weight(args: dict) -> tuple[str, bool]:
    packages, gross, divisor = args.get("packages"), args.get("gross_kg"), args.get("divisor")
    problems = []
    if not isinstance(packages, list) or not packages:
        problems.append("packages: give at least one carton size")
    else:
        for i, p in enumerate(packages):
            if not isinstance(p.get("count"), int) or p["count"] < 1:
                problems.append(f"packages[{i}].count: a whole number of cartons, 1 or more")
            if not all(isinstance(p.get(s), (int, float)) and p[s] > 0 for s in SIDES):
                problems.append(f"packages[{i}]: length_cm, width_cm and height_cm must be positive")
    if not isinstance(gross, (int, float)) or gross <= 0:
        problems.append("gross_kg: must be positive")
    if not isinstance(divisor, (int, float)) or divisor <= 0:
        problems.append("divisor: must be positive")
    if problems:
        return json.dumps({"error": "Invalid input", "problems": problems}), True

    working, cm3 = [], 0.0
    for p in packages:
        size = p["count"] * p["length_cm"] * p["width_cm"] * p["height_cm"]
        cm3 += size
        working.append(f"{p['count']} × {p['length_cm']:g}×{p['width_cm']:g}×{p['height_cm']:g} cm "
                       f"= {size:,.0f} cm³")
    volume = cm3 / divisor
    # round() first so float noise (165.00000001) doesn't round up a whole kg.
    chargeable = math.ceil(round(max(gross, volume), 6))
    working += [f"total {cm3:,.0f} cm³ ÷ {divisor:g} = {volume:.2f} kg volume weight",
                f"gross {gross:g} kg",
                f"chargeable = the greater, rounded up to a whole kg = {chargeable} kg "
                f"({'gross' if gross >= volume else 'volume'} weight)"]
    return json.dumps({"volume_kg": round(volume, 2), "gross_kg": gross, "chargeable_kg": chargeable,
                       "working": working}, ensure_ascii=False), False
