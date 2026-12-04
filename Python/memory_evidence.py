# SPDX-License-Identifier: AGPL-3.0-only
"""Validation and provenance for evidence extracted from a saved exchange."""
import hashlib
import json
import re
from typing import NamedTuple


class Evidence(NamedTuple):
    kind: str
    source: str
    quote: str
    speaker: str = ""


SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS memory_evidence(
    id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE,
    campaign TEXT NOT NULL, entity_id INTEGER NOT NULL DEFAULT 0,
    turn_id INTEGER NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
    quote TEXT NOT NULL, speaker TEXT NOT NULL, property TEXT NOT NULL,
    value TEXT NOT NULL, accepted INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS memory_evidence_entity ON memory_evidence(campaign,entity_id,property,turn_id);
CREATE INDEX IF NOT EXISTS memory_evidence_turn ON memory_evidence(campaign,turn_id);
CREATE TABLE IF NOT EXISTS memory_conflicts(
    id INTEGER PRIMARY KEY, campaign TEXT NOT NULL, entity_id INTEGER NOT NULL,
    property TEXT NOT NULL, established_value TEXT NOT NULL, established_turn INTEGER NOT NULL,
    incoming_evidence INTEGER NOT NULL, disposition TEXT NOT NULL,
    UNIQUE(entity_id, property, established_turn, incoming_evidence, disposition));
CREATE INDEX IF NOT EXISTS memory_conflicts_campaign ON memory_conflicts(campaign,id);
CREATE TABLE IF NOT EXISTS memory_extraction_failures(
    turn_id INTEGER PRIMARY KEY, failures INTEGER NOT NULL, error TEXT NOT NULL);
"""

RUMOUR = re.compile(r"\b(?:rumou?rs?|word on the street|gossip|allegedly|reportedly|supposedly|hearsay|unconfirmed)\b", re.I)
ASSUMPTION = re.compile(r"\b(?:assum\w+|speculat\w+|guess\w*|perhaps|probably|possibly|might|maybe|"
                        r"seems? to|appears? to be|what if|if it (?:was|were)|if (?:he|she|they|you) were)\b", re.I)
REPORTED = re.compile(r"\b(?:says|said|claims?|claimed|reports?|reported|tells?|told|replies|replied|"
                      r"explains?|explained|recalls?|recalled|whispers?|whispered|murmurs?|murmured|according to)\b", re.I)
DIALOGUE = re.compile(r""""[^"]*"|“[^”]*”|‘[^’]*’|(?<!\w)'[^']+'(?!\w)""")
PAST = re.compile(r"\b(?:once|formerly|previously|used to|in the past|years ago|at the time)\b", re.I)
NEGATED = re.compile(r"\b(?:not|never|no longer|isn't|wasn't|aren't|didn't|without)\b", re.I)
JSON_TOKENS = re.compile(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])', re.S)


def decode_extraction(text):
    """Recover wrappers and dangling commas without accepting a partial object."""
    if not isinstance(text, str) or not text.strip() or len(text) > 131072:
        raise ValueError("Invalid extraction response")
    text = text.strip().lstrip("\ufeff").strip()
    text = re.sub(r"^<think>.*?</think>\s*", "", text, count=1, flags=re.S | re.I)
    fenced = re.search(r"```(?:json)?\s+([\s\S]*?)\s*```", text, re.I)
    if fenced and not any(mark in text[:fenced.start()] + text[fenced.end():] for mark in "{}[]`"):
        text = fenced[1]
    start = text.find("{")
    if start < 0 or any(mark in text[:start] for mark in ("[", "]", "}")):
        raise ValueError("Missing complete extraction object")
    text = JSON_TOKENS.sub(lambda match: "" if match[0] == "," else match[0], text[start:])

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate extraction key")
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("Invalid extraction constant")

    value, end = json.JSONDecoder(object_pairs_hook=unique, parse_constant=invalid_constant).raw_decode(text)
    if any(mark in text[end:] for mark in "{}[]`"):
        raise ValueError("Ambiguous extraction response")
    return value


def flattened(text):
    return " ".join(text.split()) if isinstance(text, str) else ""


def contains(text, phrase):
    return bool(phrase and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text, re.I))


def evidence_span(text, quote):
    """Return the literal matching span, with its surrounding narrated clause."""
    text, quote = flattened(text), flattened(quote)
    if not quote or len(quote) > 400:
        return None
    match = re.search(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", text, re.I)
    if not match:
        return None
    start, end = match.span()
    # Do not let a reporting or negation cue bleed in from another sentence.
    left = max(text.rfind(mark, 0, start) for mark in ".!?;") + 1
    right = end if match.group().endswith((".", "!", "?", ";")) else min(
        (pos for mark in ".!?;" if (pos := text.find(mark, end)) >= 0), default=len(text)
    )
    sentence = text[left:right].strip()
    in_dialogue = any(start < part.end() and end > part.start() for part in DIALOGUE.finditer(text))
    return match.group(), sentence, in_dialogue


def classify_span(sentence, in_dialogue):
    if RUMOUR.search(sentence):
        return "rumour"
    if ASSUMPTION.search(sentence):
        return "assumption"
    if in_dialogue or REPORTED.search(sentence):
        return "npc_claim"
    return "observed"


def validate_fact(fact, value, gm, player, correction, labels, current, other_names):
    property_words = re.findall(r"[^\W_]+", fact.get("key", ""))
    if (correction and any(contains(player, label) for label in labels)
            and any(contains(player, word) for word in property_words) and contains(flattened(player), value)):
        span = evidence_span(player, fact.get("evidence") or value)
        if span and contains(span[1], value):
            return Evidence("correction", "player", span[1][:400]), True
    span = evidence_span(gm, fact.get("evidence") or value)
    if not span:
        return None, False
    quote, sentence, in_dialogue = span
    if not contains(quote, value):
        return None, False
    subject_span = sentence
    own = {label.casefold() for label in labels}
    for other in other_names:
        if other.casefold() not in own and any(other.casefold().startswith(label + " ") for label in own):
            subject_span = re.sub(r"(?<!\w)" + re.escape(other) + r"(?!\w)", "", subject_span, flags=re.I)
    named = any(contains(subject_span, label) for label in labels)
    if named and any(re.search(
        re.escape(label) + r"['’]s\s+(?:father|mother|child|sibling|brother|sister|friend|partner|companion)\b",
        sentence, re.I,
    ) for label in labels):
        return None, False
    if not named and not (any(contains(player, label) for label in labels) and re.match(
        r"^(?:he|she|they|it|his|her|their|its)\b", sentence, re.I
    )):
        return None, False
    kind = classify_span(sentence, in_dialogue)
    declared = fact.get("kind")
    if kind == "observed" and declared in {"npc_claim", "rumour", "assumption"}:
        # Preserve the uncertainty declared by the extractor, subject to a real source span.
        kind = declared
    before_value = sentence.casefold().split(value.casefold(), 1)[0].rsplit(" but ", 1)[-1]
    contradicted = bool(NEGATED.search(before_value))
    dated = bool(current and PAST.search(before_value))
    if kind == "observed" and (contradicted or dated):
        return Evidence("historical" if dated else "negated", "gm", sentence[:400]), False
    return Evidence(kind, "gm", sentence[:400]), kind == "observed"


def save_evidence(db, campaign, turn_id, evidence, *, entity=0, key="", value="", accepted=False):
    fingerprint = hashlib.sha256(json.dumps(
        [campaign, turn_id, entity, *evidence, key, value], ensure_ascii=False
    ).encode()).hexdigest()
    db.execute("""
        INSERT OR IGNORE INTO memory_evidence(
            fingerprint,campaign,entity_id,turn_id,kind,source,quote,speaker,property,value,accepted)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)
    """, (fingerprint, campaign, entity, turn_id, *evidence, key, value, int(accepted)))
    return db.execute("SELECT id FROM memory_evidence WHERE fingerprint=?", (fingerprint,)).fetchone()[0]


def save_conflict(db, campaign, entity, key, previous, evidence_id, disposition):
    db.execute("""
        INSERT OR IGNORE INTO memory_conflicts(
            campaign,entity_id,property,established_value,established_turn,incoming_evidence,disposition)
        VALUES(?,?,?,?,?,?,?)
    """, (campaign, entity, key, previous["value"], previous["turn_id"], evidence_id, disposition))


CONTACT = re.compile(
    r"\b(?:greet\w*|meet\w*|met|speak\w*|spoke|talk\w*|address\w*|ask\w*|"
    r"approach\w*|trade\w*|buy|sell\w*|aid\w*|help\w*|rescu\w*|fight\w*|attac[k]\w*|"
    r"confront\w*|hire\w*|thank\w*|answer\w*|repl\w*|introduc\w*|offer\w*|hands?|gave|gives?)\b",
    re.I,
)


def interacted(labels, player, gm, quote):
    """Require a concrete exchange with the player, beyond named scenery."""
    if not quote or re.fullmatch(r"\s*\([\s\S]*\)\s*", player):
        return False
    for text, partner in ((player, r"\b(?:i|we)\b"), (gm, r"\b(?:you|your party|the party)\b")):
        span = evidence_span(text, quote)
        if not span:
            continue
        _, sentence, _ = span
        directly_named = any(contains(sentence, label) and not re.search(
            r"\b(?:about|regarding|mentions?|speaks? of|news of)\s+(?:the\s+)?"
            + re.escape(label) + r"(?!\w)", sentence, re.I
        ) for label in labels)
        if CONTACT.search(sentence) and re.search(partner, sentence, re.I) and (
            directly_named
            or (text == player and re.search(r"\b(?:your name|who are you|ask (?:him|her|them) (?:their|her|his) name)\b", sentence, re.I)
                and any(contains(gm, label) for label in labels))
        ) and not (RUMOUR.search(sentence) or ASSUMPTION.search(sentence)):
            return True
    return False
