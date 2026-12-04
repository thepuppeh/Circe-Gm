# SPDX-License-Identifier: AGPL-3.0-only
"""Resolve the hierarchy of confirmed scene locations from campaign facts and public lore."""
import json
from pathlib import Path
import re


LEVELS = ("region","settlement","district","building","room")
TYPE_WORDS = {
    "region":{"region","province","realm","country"},
    "settlement":{"city","town","village","hamlet","metropolis","settlement","borough"},
    "district":{"district","ward","quarter","marketplace","docks","neighborhood","plaza","square","street","pier"},
    "building":{"building","inn","tavern","shop","smithy","temple","house","warehouse","forge"},
    "room":{"room","chamber","hall","floor","attic","cellar","basement","kitchen","bedroom","taproom"},
}
LORE = json.loads(Path(__file__).with_name("settlement_examples.json").read_text(encoding="utf-8"))


def key(value):
    return " ".join(re.findall(r"[^\W_]+",value.casefold()))


def location_facts(db, campaign, label):
    rows = db.execute("""SELECT DISTINCT e.id,e.name FROM entities e LEFT JOIN aliases a ON a.entity_id=e.id
                         WHERE e.campaign=? AND e.category='location' AND (e.name=? COLLATE NOCASE OR a.alias=? COLLATE NOCASE)
                         AND NOT EXISTS (SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)""",
                      (campaign,label,label)).fetchall()
    if len(rows) != 1:
        return label, {}
    ident,name = rows[0]
    return name,dict(db.execute("SELECT key,value FROM facts WHERE entity_id=?",(ident,)))


def classify(label, facts):
    explicit = facts.get("place_type") or facts.get("location_type") or facts.get("type","")
    if explicit:
        terms = set(key(explicit).split())
        level = next((level for level in reversed(LEVELS) if terms & TYPE_WORDS[level]),None)
        if level:
            return level
    if facts.get("settlement_type") or facts.get("population") or facts.get("settlement_level"):
        return "settlement"
    terms = set(key(explicit or label).split())
    return next((level for level in reversed(LEVELS) if terms & TYPE_WORDS[level]),None)


def hierarchy(db, campaign, label, previous=None, *, visited=()):
    if not label:
        return {}
    canonical,facts = location_facts(db,campaign,label)
    if key(canonical) in visited or len(visited) >= len(LEVELS):
        return {}
    lore = LORE.get(key(canonical),{})
    known = {level:facts.get(level) or lore.get(level) for level in LEVELS}
    level = classify(canonical,facts) or lore.get("kind")
    # A qualified source label can identify named enclosing places.
    qualifiers = re.split(r"\s+(?:in|of|within)\s+|['’]s\s+",canonical,flags=re.I)
    if len(qualifiers) > 1:
        for candidate in qualifiers:
            root, root_facts = location_facts(db,campaign,candidate)
            root_lore = LORE.get(key(root),{})
            parent = classify(root,root_facts) or root_lore.get("kind")
            parents = LEVELS[:LEVELS.index(level)] if level else ("region","settlement")
            if parent in parents and not known[parent]:
                known[parent] = root_lore.get(parent,root)
    if level:
        known[level] = lore.get(level,canonical)
        for parent in reversed(LEVELS[:LEVELS.index(level)]):
            if known[parent]:
                ancestors = hierarchy(db,campaign,known[parent],visited=(*visited,key(canonical)))
                for ancestor in LEVELS[:LEVELS.index(parent)]:
                    known[ancestor] = known[ancestor] or ancestors.get(ancestor)
    if level in {"district","building","room"} and previous:
        if not known["settlement"] or key(known["settlement"]) == key(previous.get("settlement","")):
            for parent in LEVELS[:LEVELS.index(level)]:
                known[parent] = known[parent] or previous.get(parent)
    if known["settlement"]:
        _, root_facts = location_facts(db,campaign,known["settlement"])
        root_lore = LORE.get(key(known["settlement"]),{})
        known["region"] = known["region"] or root_facts.get("region") or root_lore.get("region")
    return {k:v for k,v in known.items() if v}


def settlement_facts(label):
    lore = LORE.get(key(label),{})
    return {k:v for k,v in lore.items() if k != "kind"}


def referenced_places(text):
    normalized = " " + key(text) + " "
    return [entry.get(entry["kind"],label) for label,entry in LORE.items() if f" {label} " in normalized]


def settlement_record(db, campaign, label):
    canonical,facts = location_facts(db,campaign,label)
    named = "name:" + key(canonical)
    ident = db.execute("SELECT id FROM entities WHERE campaign=? AND category='location' AND name=? COLLATE NOCASE",
                       (campaign,canonical)).fetchone()
    stored = db.execute("SELECT 1 FROM merchant_settlements WHERE campaign=? AND settlement=?",
                        (campaign,named)).fetchone()
    identity = f"location:{ident[0]}" if ident and not stored else named
    return identity, {"settlement":canonical,**settlement_facts(canonical),**facts}
