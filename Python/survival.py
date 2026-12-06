# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only public projection from Foundry's survival controls."""
from campaign_clock import clock_reading, tick
from exploration import label


def bounded(value, maximum):
    return value if type(value) is int and 0 <= value <= maximum else None


def portions(value):
    if not isinstance(value, dict):
        return None
    result = {key: bounded(value.get(key), 1_000_000) for key in ("food", "water")}
    return result if all(amount is not None for amount in result.values()) else None


def public_survival(clock):
    if not clock_reading(clock):
        return {}
    value = clock.get("supplies")
    if not isinstance(value, dict) or value.get("mode") not in ("standard", "detailed"):
        return {}
    totals = portions(value.get("totals"))
    if totals is None:
        return {}
    context = {"mode": value["mode"], "totals": totals}
    for key in ("requirements", "provisionDays"):
        result = portions(value.get(key)) if key == "requirements" else bounded(value.get(key), 366)
        if result is not None:
            context[key] = result
    people = value.get("people")
    if isinstance(people, list):
        context["people"] = [
            {"name": label(row["name"]), **{key: row.get(key) is True for key in ("hungry", "thirsty", "fatigued")}}
            for row in people[:40] if isinstance(row, dict) and label(row.get("name"))
        ]
    report = value.get("lastCheck")
    if (isinstance(report, dict) and label(report.get("actor")) and report.get("skill") in ("survival", "society")
            and bounded(report.get("degree"), 3) is not None and bounded(report.get("people"), 65) is not None
            and tick(report.get("tick")) and report["tick"] <= clock["tick"]):
        context["lastCheck"] = {"actor": label(report["actor"]), "skill": report["skill"], "degree": report["degree"],
                                "people": report["people"], "water": report.get("water") is True}
    return context


def supply_answer(context):
    if not context:
        return "Foundry hasn’t supplied a current provisions report."
    totals = context["totals"]
    text = f"Foundry shows {totals['food']} food and {totals['water']} drinking-water portions."
    if requirements := context.get("requirements"):
        if requirements["food"] or requirements["water"]:
            text += f" The remaining trip is projected to need {requirements['food']} food and {requirements['water']} water portions."
    if days := context.get("provisionDays"):
        text += f" The party can cover {'at least ' if days == 366 else ''}{days} full days at its current requirements."
    conditions = [row["name"] + " is " + ", ".join(key for key in ("hungry", "thirsty", "fatigued") if row[key])
                  for row in context.get("people", []) if any(row[key] for key in ("hungry", "thirsty", "fatigued"))]
    return text + (" " + ". ".join(conditions) + "." if conditions else "")
