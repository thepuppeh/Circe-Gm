# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only answers and short-lived references to confirmed campaign subjects."""
from collections import OrderedDict
from time import monotonic

from action_planning import resolve_reference
from campaign_clock import active_deadlines, clock_reading, schedule_snapshot


NPC_FIELDS = {
    "identity": ("ancestry", "pronouns", "appearance", "occupation", "role"),
    "occupation": ("occupation", "role", "duties"),
    "relationship": ("relationship", "relationships"),
}
NPC_FIELDS["known"] = tuple(dict.fromkeys(field for fields in NPC_FIELDS.values() for field in fields))


class RecentSubjects:
    """Keep factual follow-ups scoped to a character, campaign and current scene."""

    def __init__(self):
        self._recent = OrderedDict()

    def get(self, campaign, actor, scene):
        entry = self._recent.get((campaign, actor))
        if not entry or entry[0] != (scene or {}).get("id") or entry[1] < monotonic():
            return ()
        return entry[2]

    def remember(self, campaign, actor, scene, ids):
        if not actor or not ids:
            return
        key = campaign, actor
        self._recent[key] = (scene or {}).get("id"), monotonic() + 600, tuple(ids)
        self._recent.move_to_end(key)
        if len(self._recent) > 256:
            self._recent.popitem(last=False)


def npc_view(memory, campaign, text, scene, remembered):
    direct = memory.matching_ids(campaign, text, category="npc")
    speakers = (scene or {}).get("conversation") or []
    current = memory.matching_ids(campaign, speakers[0], category="npc") if len(speakers) == 1 else []
    ids = list(dict.fromkeys([*direct, *current, *remembered]))
    people = [person for person in memory.entities(campaign, ids) if person["category"] == "npc"]
    # Ignore any reference removed by a correction or marked private since the last turn.
    visible = {person["id"] for person in people}
    return {"named": [eid for eid in direct if eid in visible],
            "focus": [eid for eid in (current or remembered) if eid in visible],
            "people": people}


def npc_answer(view, target, topic):
    people = view["people"]
    named, focus = view["named"], view["focus"]
    candidates = [person for person in people if person["id"] in (named or focus)]
    # An explicit name can narrow a joint question. A model-proposed name by itself
    # cannot select among multiple unnamed antecedents.
    person = resolve_reference(target, candidates) if named and target else None
    if person is None and len(candidates) == 1:
        person = candidates[0]
    if person is None:
        if candidates:
            return "Which person do you mean? " + ", ".join(sorted(person["name"] for person in candidates)) + ".", ()
        return "I couldn't identify a unique NPC from the public campaign record.", ()
    fields = NPC_FIELDS[topic]
    facts = [f"{field.capitalize()}: {person['facts'][field]}" for field in fields if person["facts"].get(field)]
    if topic == "relationship":
        facts.extend(f"Recorded connection: {link['kind']} · {link['name']}"
                     for link in person["connections"] if link["category"] == "npc")
    answer = f"{person['name']} — " + ("; ".join(dict.fromkeys(facts)) if facts
                                      else "I don't have that detail in the public record.")
    return answer, tuple(named or [person["id"]])


def vitality_answer(data):
    sheet = data.get("character")
    sheet = sheet if isinstance(sheet, dict) else {}
    hp = sheet.get("hp")
    hp = hp if isinstance(hp, dict) else {}
    current, maximum = hp.get("current", data.get("hp")), hp.get("max", data.get("maxHp"))
    health = f"HP {current}/{maximum}" if type(current) is int and type(maximum) is int else "HP unconfirmed"
    if type(hp.get("temp")) is int and hp["temp"] > 0:
        health += f" ({hp['temp']} temporary HP)"
    conditions = sheet.get("conditions")
    if not isinstance(conditions, list):
        return f"{health}. Foundry hasn't supplied the active conditions."
    labels = [str(row["name"]) + (f" {row['value']}" if type(row.get("value")) is int else "")
              for row in conditions if isinstance(row, dict) and isinstance(row.get("name"), str)]
    return f"{health}. Active conditions: {', '.join(labels) if labels else 'none'}."


def deadline_answer(snapshot):
    clock = clock_reading(snapshot)
    if not clock:
        return "Foundry hasn't supplied a confirmed campaign clock or schedule."
    try:
        schedule_snapshot(snapshot)
    except ValueError:
        return "Foundry hasn't supplied a confirmed public schedule."
    deadlines = active_deadlines(snapshot, clock["tick"])
    if not deadlines:
        return "No public deadlines are pending."
    lines = []
    for event in deadlines:
        seconds = event["seconds_remaining"]
        hours, minutes = divmod((seconds + 59) // 60, 60)
        when = "due now" if not seconds or event["status"] == "due" else f"in {hours} h {minutes:02d} min"
        lines.append(f"{event['title']} · {when}")
    return "Public deadlines\n" + "\n".join(lines)
