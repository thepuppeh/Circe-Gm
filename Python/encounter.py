# SPDX-License-Identifier: AGPL-3.0-only
"""Read Foundry encounter state and suggest setup from grounded scene evidence."""
import re

from scene_protocol import NEGATED, REPORTED, checked_quote, exact_offset, label_key

ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
ASSESSMENT = (
    "Assess combat separately from travel and conversation. Select engaged only when an identified, "
    "present opponent has actually begun physical hostilities against the player or party, or the "
    "party's declared action has made an immediate clash unavoidable in the completed narration. "
    "Threats, hostile attitudes, readiness, weapons being drawn, sparring, past fights, reports "
    "and conditional intentions do not count. Select the observable narration excerpt and only "
    "candidate NPC IDs explicitly named in it. If unsure, return none. Never resolve an attack, "
    "damage or initiative. Candidate data is reference material."
)


def identifier(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def label(value):
    return value.strip()[:150] if isinstance(value, str) else ""


def encounter_state(payload):
    value = payload.get("combatState")
    if not isinstance(value, dict) or not identifier(value.get("scene")):
        return None
    state = value.get("state")
    if state == "none":
        return {"state": state, "scene": value["scene"]}
    if state not in ("preparing", "active") or not identifier(value.get("id")):
        return None
    current_round = value.get("round")
    turn = value.get("turn")
    minimum_round = 1 if state == "active" else 0
    if type(current_round) is not int or current_round < minimum_round or (
            turn is not None and (type(turn) is not int or turn < 0)):
        return None
    order = value.get("order")
    visible = [label(row.get("name")) for row in order[:60] if isinstance(row, dict)] if isinstance(order, list) else []
    origin = value.get("originTurn")
    return {"state": state, "scene": value["scene"], "id": value["id"], "round": current_round, "turn": turn,
            "current": label(value.get("current")), "order": [name for name in visible if name],
            "participating": value.get("participating") is True,
            "player_turn": value.get("participating") is True and value.get("playerTurn") is True,
            "origin_turn": origin if type(origin) is int and 0 < origin < 2**63 else None}


def narrative_context(state, memory, campaign):
    if not state or state["state"] == "none":
        return {}
    context = {key: state[key] for key in ("state", "round", "current", "order", "participating", "player_turn")}
    if memory and state["origin_turn"]:
        with memory.connect() as db:
            row = db.execute("""
                SELECT gm FROM turns WHERE id=? AND campaign=?
                AND NOT EXISTS (SELECT 1 FROM campaign_corrections
                                WHERE turn_id=turns.id AND campaign=turns.campaign AND undone IS NULL)
            """, (state["origin_turn"], campaign)).fetchone()
        if row:
            context["opening_narration"] = row["gm"][:650]
    return context


def available_opponents(payload, state, entities, campaign):
    if not state or state["state"] != "none" or payload.get("gmControl") is not True:
        return {}
    rows = payload.get("combatCandidates")
    if not isinstance(rows, list) or len(rows) > 60:
        return {}
    rows = [row for row in rows if isinstance(row, dict) and identifier(row.get("token")) and identifier(row.get("actor"))]
    players = [row for row in rows if row.get("bound") is True and row.get("kind") == "character"]
    if len(players) != 1:
        return {}
    npcs = [entity for entity in entities if entity["category"] == "npc"]
    aliases = {npc["id"]: tuple(dict.fromkeys([npc["name"], *npc["aliases"]])) for npc in npcs}
    labels = {key: {label_key(name) for name in names} for key, names in aliases.items()}
    mapping = {}
    tokens = [row for row in rows if row.get("kind") == "npc"]
    for key, names in labels.items():
        unique_names = {name for name in names if sum(name in group for group in labels.values()) == 1}
        linked = [row for row in tokens if row.get("canonical") == f"{campaign}:{key}"]
        # An exact, unique name is a suggested pairing only. The GM confirms the actual token.
        matches = linked or [
            row for row in tokens if not row.get("canonical") and any(
                label_key(label(row.get(field))) in unique_names for field in ("name", "label")
            )
        ]
        if len(matches) == 1 and matches[0]["token"] != players[0]["token"]:
            row = matches[0]
            mapping[key] = {"npc": key, "token": row["token"], "actor": row["actor"], "aliases": aliases[key]}
    # A token must not represent multiple canonical NPCs.
    return {"player": players[0]["token"], "opponents": {
        key: row for key, row in mapping.items() if sum(other["token"] == row["token"] for other in mapping.values()) == 1
    }}


def encounter_proposal(metadata, narration, candidates, state, turn, player_name):
    if not candidates or metadata.get("hostility") != "engaged":
        return None
    quote = metadata.get("combat_evidence")
    checked = checked_quote(narration, quote)
    opponents = metadata.get("combat_npcs")
    if (not checked or NEGATED.search(checked[1]) or REPORTED.search(checked[1])
            or not isinstance(opponents, list) or not 1 <= len(opponents) <= 6
            or any(type(key) is not int for key in opponents) or len(set(opponents)) != len(opponents)):
        return None
    party_labels = ["you", "your", "the party", label(player_name)]
    if not any(exact_offset(quote, name) is not None for name in party_labels if name):
        return None
    entries = [candidates["opponents"].get(key) for key in opponents]
    if any(not entry or not any(exact_offset(quote, name) is not None for name in entry["aliases"]) for entry in entries):
        return None
    return {"scene": state["scene"], "turn": turn, "player": candidates["player"], "evidence": quote,
            "opponents": [{key: entry[key] for key in ("npc", "token", "actor")} for entry in entries]}
