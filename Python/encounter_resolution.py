# SPDX-License-Identifier: AGPL-3.0-only
"""Durable, idempotent campaign record of adjudicated Foundry encounters."""
import json
import re

OUTCOMES = {
    "victory": "Victory", "defeat": "Defeat", "enemy-retreat": "Enemy escape", "player-retreat": "Party escape",
    "surrender": "Surrender accepted", "ceasefire": "Negotiated ceasefire", "capture": "Capture",
    "interrupted": "Interrupted encounter", "abandoned": "Abandoned encounter",
}
STATES = {"unknown", "active", "down", "defeated", "dying", "unconscious", "dead"}
DISPOSITIONS = {"", "retreating", "escaped", "surrendered", "captured"}


def text(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or required and not value.strip():
        raise ValueError("Invalid encounter text field.")
    return " ".join(value.split())


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", value):
        raise ValueError("Invalid encounter identity.")
    return value


def participant(raw):
    if not isinstance(raw, dict):
        raise ValueError("Invalid encounter participant.")
    fields = {name: text(raw.get(name), 180, required=name in {"actor", "name"})
              for name in ("actor", "token", "name", "side", "state", "disposition")}
    if fields["state"] not in STATES or fields["disposition"] not in DISPOSITIONS:
        raise ValueError("Invalid mechanical state or disposition.")
    values = {name: raw.get(name) for name in ("hp", "maxHp", "level", "npc")}
    if any(v is not None and (type(v) is not int or abs(v) > 10**9) for v in values.values()):
        raise ValueError("Invalid encounter statistics.")
    notes = {}
    for key in ("conditions", "actions"):
        items = raw.get(key, [])
        if not isinstance(items, list) or len(items) > 20:
            raise ValueError("Invalid encounter evidence.")
        notes[key] = [text(item, 75, required=True) for item in items]
    return {**fields, **values, **notes, "id": identifier(raw.get("id")),
            "pc": raw.get("pc") is True, "overcome": raw.get("overcome") is True,
            "hidden": raw.get("hidden") is True}


class EncounterHistory:
    def __init__(self, connect):
        self.connect = connect
        with connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS encounter_outcomes(
                    campaign TEXT NOT NULL, id TEXT NOT NULL, scene TEXT NOT NULL, body TEXT NOT NULL,
                    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(campaign,id));
                CREATE INDEX IF NOT EXISTS encounter_outcomes_scene
                    ON encounter_outcomes(campaign,scene,created);
                CREATE TABLE IF NOT EXISTS encounter_rewards(
                    campaign TEXT NOT NULL, encounter TEXT NOT NULL, id TEXT NOT NULL,
                    body TEXT NOT NULL, PRIMARY KEY(campaign,encounter,id));
            """)

    def save(self, campaign, raw):
        if not isinstance(raw, dict) or raw.get("kind") not in OUTCOMES:
            raise ValueError("Invalid encounter outcome.")
        ident, scene = identifier(raw.get("id")), identifier(raw.get("scene"))
        roster = raw.get("participants")
        xp = raw.get("xp")
        if not isinstance(roster, list) or not 1 <= len(roster) <= 100 or type(xp) is not int or not 0 <= xp <= 100000:
            raise ValueError("Invalid encounter participants or XP.")
        clean = [participant(row) for row in roster]
        if len({row["id"] for row in clean}) != len(clean):
            raise ValueError("Duplicate encounter participants.")
        record = {"id": ident, "scene": scene, "kind": raw["kind"], "place": text(raw.get("place"), 180),
                  "terms": text(raw.get("terms"), 700), "publicTerms": raw.get("publicTerms") is True,
                  "participants": clean, "xp": xp}
        # A retry returns the saved record. A different payload cannot overwrite history.
        body = json.dumps(record, sort_keys=True, ensure_ascii=False)
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO encounter_outcomes(campaign,id,scene,body) VALUES(?,?,?,?)",
                       (campaign, ident, scene, body))
            stored = db.execute("SELECT body FROM encounter_outcomes WHERE campaign=? AND id=?",
                                (campaign, ident)).fetchone()
        if stored["body"] != body:
            raise ValueError("That encounter already has a different recorded conclusion.")
        return record

    def get(self, campaign, scene, ident):
        with self.connect() as db:
            row = db.execute("SELECT body FROM encounter_outcomes WHERE campaign=? AND scene=? AND id=?",
                             (campaign, scene, ident)).fetchone()
        return json.loads(row["body"]) if row else None

    def recent(self, campaign, scene=None, limit=8):
        with self.connect() as db:
            records = db.execute("""
                SELECT body FROM encounter_outcomes WHERE campaign=? AND (? IS NULL OR scene=?)
                ORDER BY created DESC,rowid DESC LIMIT ?""", (campaign, scene, scene, limit)).fetchall()
        return [json.loads(row["body"]) for row in records]

    def reward(self, campaign, raw):
        ident, reward = identifier(raw.get("encounter")), identifier(raw.get("reward"))
        with self.connect() as db:
            row = db.execute("SELECT body FROM encounter_outcomes WHERE campaign=? AND id=?",
                             (campaign, ident)).fetchone()
            if not row:
                raise ValueError("No matching encounter.")
            record = json.loads(row["body"])
            if raw.get("kind") == "xp":
                actor = text(raw.get("actor"), 180, required=True)
                if (reward != "xp-" + actor.rsplit(".", 1)[-1] or record["xp"] <= 0 or
                        not any(p["actor"] == actor and p["pc"] for p in record["participants"])):
                    raise ValueError("This actor has no award for the encounter.")
                value = {"kind": "xp", "actor": actor, "amount": record["xp"]}
            elif raw.get("kind") == "loot":
                receipt = db.execute("SELECT receipt FROM verified_inventory_transactions WHERE campaign=? AND transaction_id=?",
                                     (campaign, reward)).fetchone()
                if not receipt or json.loads(receipt["receipt"])["kind"] != "loot":
                    raise ValueError("The loot transfer has no verified inventory receipt yet.")
                value = {"kind": "loot", "receipt": json.loads(receipt["receipt"])}
            else:
                raise ValueError("Invalid encounter reward type.")
            body = json.dumps(value, sort_keys=True, ensure_ascii=False)
            db.execute("INSERT OR IGNORE INTO encounter_rewards VALUES(?,?,?,?)", (campaign, ident, reward, body))
            saved = db.execute("SELECT body FROM encounter_rewards WHERE campaign=? AND encounter=? AND id=?",
                               (campaign, ident, reward)).fetchone()
            if saved["body"] != body:
                raise ValueError("A different reward already uses this identity.")
        return value

    def evidence(self, campaign, query, location="", subjects=(), *, latest=False, partial=False):
        words = re.findall(r"[^\W_]+", query.casefold())
        phrases = set(zip(words, words[1:]))

        def names(label):
            if re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", query, re.I):
                return True
            known = re.findall(r"[^\W_]+", label.casefold())
            return partial and bool(phrases.intersection(zip(known, known[1:])))

        evidence = []
        for record in self.recent(campaign, limit=64):
            visible = [p for p in record["participants"] if not p["hidden"]]
            labels = [p["name"] for p in visible if p["side"] == "opposition"]
            place = record["place"]
            mentioned = any(p["npc"] in subjects for p in visible if p["npc"] is not None) or any(names(label) for label in labels)
            if not (latest or mentioned or place and (place.casefold() == location.casefold() or names(place))):
                continue
            states = [p["name"] + " (" + (p["disposition"] or p["state"]) + ")" for p in visible if p["side"] == "opposition"]
            summary = OUTCOMES[record["kind"]] + (f" at {place}" if place else "")
            if states:
                summary += ". " + ", ".join(states)
            if record["publicTerms"] and record["terms"]:
                summary += ". Agreement or consequence: " + record["terms"]
            if states:
                evidence.append(summary[:600])
            if len(evidence) == (1 if latest else 3):
                break
        return evidence
