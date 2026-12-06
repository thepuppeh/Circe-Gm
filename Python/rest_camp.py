# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only public context for confirmed native camp activities."""
from campaign_clock import clock_reading
from exploration import label


def minutes(value, maximum=1440):
    return value if type(value) is int and 0 <= value <= maximum else None


def public_camp(clock):
    if not clock_reading(clock):
        return {}
    value = clock.get("camp")
    if not isinstance(value, dict) or value.get("status") not in ("planned", "resting", "paused", "complete", "abandoned"):
        return {}
    result = {key: label(value.get(key)) for key in ("status", "kind", "shelter", "place", "watch")
              if label(value.get(key))}
    for key in ("minutes", "plannedMinutes", "preparationMinutes"):
        if (amount := minutes(value.get(key))) is not None:
            result[key] = amount
    participants = value.get("participants")
    if isinstance(participants, list):
        result["participants"] = []
        for row in participants[:24]:
            if not isinstance(row, dict) or not label(row.get("name")):
                continue
            facts = {"name":label(row["name"]), "prepared":row.get("prepared") is True}
            for key,limit in (("sleepMinutes",1440),("healed",10000),("hp",10000),("maxHP",10000)):
                if (amount := minutes(row.get(key),limit)) is not None:
                    facts[key] = amount
            gear = row.get("gear")
            if isinstance(gear, list):
                facts["gear"] = [{"name":label(item["name"]), "quantity":item["quantity"]} for item in gear[:12]
                                 if isinstance(item,dict) and label(item.get("name")) and minutes(item.get("quantity"),1000)]
            conditions = row.get("conditions")
            if isinstance(conditions, list):
                facts["conditions"] = [name for item in conditions[:16] if (name:=label(item))]
            result["participants"].append(facts)
    return result


def camp_answer(context):
    if not context:
        return "Foundry hasn’t supplied a current camp report."
    lines = [f"{context.get('kind', 'Camp')} · {context['status']}."]
    if "minutes" in context and "plannedMinutes" in context:
        lines.append(f"{context['minutes']} of {context['plannedMinutes']} planned camp minutes have elapsed.")
    if name := context.get("watch"):
        lines.append(f"{name} is assigned to the current watch.")
    if context["status"] in ("planned","resting","paused") and not any(
        "healed" in member for member in context.get("participants",[])
    ):
        lines.append("Rest recovery is still pending.")
    for member in context.get("participants",[]):
        if "healed" in member:
            lines.append(f"Foundry recorded {member['healed']} HP of rest recovery for {member['name']}.")
        if member["prepared"]:
            lines.append(f"{member['name']} completed daily preparations.")
    return " ".join(lines)
