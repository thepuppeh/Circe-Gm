# SPDX-License-Identifier: AGPL-3.0-only
"""Narration contract and grounded state changes shared by play and recovery."""
import re
from dataclasses import dataclass
from location_labels import MAX_LOCATION_LABEL, grounded_label, location_label, location_phrase

from memory_evidence import ASSUMPTION, DIALOGUE, NEGATED, PAST, RUMOUR, contains, evidence_span


def object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


SCENE_SCHEMA = object_schema({
    "movement": {"type": "string", "enum": ["none", "departure", "arrival", "blocked"]},
    "destination": {"type": "string", "maxLength": MAX_LOCATION_LABEL},
    "movement_evidence": {"type": "string", "maxLength": 250},
    "conversation": {"type": "string", "enum": ["keep", "focus", "close"]},
    "speaker": {"type": "string", "maxLength": 100},
    "conversation_evidence": {"type": "string", "maxLength": 250},
})
SCENE_INSTRUCTIONS = """
Scene fields describe the completed outcome in the GM narration. Use movement
arrival only when the party physically reaches a place, departure if they leave
without reaching another place, blocked if travel fails before they leave, or
none for plans, hypothetical travel and unchanged settings. A new directly
experienced setting can confirm arrival without a verb like "arrive". Use the
full place name and any narrated floor, building, street, district or settlement
that qualifies it. Use a place noun, never an order or direction word alone.
For focus, use the NPC being directly addressed or addressing the party.
An unnamed speaker can be a short role copied literally from narration. Close
only when the current conversation actually ends. Keep for no change. Select
a short excerpt of narrator prose that proves each change. Directions, gestures,
distant scenery, permission and views of a destination do not establish that the
party moved. If an obstacle prevents traversal, describe the last confirmed state.
"""
NONACTUAL = re.compile(r"\b(?:if|would|could|might|intend to|plan to|will|about to|imagine|"
                       r"on (?:your|their) way to|in the distance)\b", re.I)
REPORTED = re.compile(r"\b(?:says|said|claims?|claimed|reports?|tells?|told|according to)\b", re.I)
APPROACH_ONLY = re.compile(r"\b(?:approach|approaches|head(?:s)? toward(?:s)?|"
                           r"(?:(?:you|the party) (?:can )?(?:spot|see|glimpse))|"
                           r"(?:map|chart|diagram) (?:shows?|marks?|depicts?))\b", re.I)
DEPARTURE = re.compile(r"\b(?:leave|leaves|leaving|left|exits?|depart\w*|"
                       r"(?:walk|step)\w* (?:out|away)|set(?:s)? (?:off|out))\b", re.I)
PARTY_DEPARTURE = re.compile(r"\b(?:you|the party)\s+(?:(?:then|finally|successfully)\s+)?"
                            r"(?:leave(?:s)?|depart(?:s)?|(?:step|walk)(?:s)? (?:out|away)|exit(?:s)?|"
                            r"head(?:s)? out of|set(?:s)? (?:off|out) from)\b", re.I)
BLOCK = re.compile(r"\b(?:cannot|can['’]t|unable|blocked|blocks?|prevent\w*|"
                   r"stop\w*|remain\w*|turn\w* back|barred|refused)\b", re.I)
BLOCKED_TRAVERSAL = re.compile(
    r"\b(?:interrupt\w+ (?:your|the) (?:walk|journey|travel|route)|"
    r"block\w* (?:your way|the (?:road|path|route))|forced (?:to stop|back)|turn(?:ed)? back|"
    r"(?:cannot|can['’]t|fail to|unable to|never) (?:pass|cross|enter|climb|leave|make it|reach)|"
    r"stop(?:ped)? (?:short|before reaching)|(?:still|remain) (?:in|inside)|"
    r"(?:(?:you|the party) (?:but )?|but )(?:fall|slip|slid)\w* (?:back|down)|"
    r"(?:you|the party) (?:stay|remain|wait)\w* (?:outside|at the foot|on this side)|"
    r"(?:shuts?|slams?|closes?|collapses?)\b[^.!?;]{0,60}\bbefore (?:you|the party) "
    r"(?:cross|pass|enter|reach))\b", re.I)
PARTY = re.compile(r"\b(?:you|your|the party)\b", re.I)
PLAYER_MOVED = re.compile(
    r"\b(?:you|the party)\s+(?:(?:then|finally|successfully|now)\s+)?"
    r"(?:arrive\w*|reach(?:es)?(?!\s+(?:up|down|out|over|forward|back|towards?)\b)|"
    r"enter\w*|emerge\w*|return\w*\s+to|make it\s+to|cross\w*\s+(?!(?:your|their)\s+arms\b)|"
    r"find (?:yourself|yourselves)|"
    r"climb\w*\s+[^.!?;]{1,60}\b(?:stairs|steps|ladder)\s+to|"
    r"(?:[^.!?;]{1,65}\band\s+)?(?:step|walk|climb|move)\w*\s+(?:out\s+)?(?:into|onto|inside|through|past))\b|"
    r"\b(?:leads?|escorts?|guides?)\s+(?:you|the party)\s+into\b", re.I)
PLAYER_PRESENT = re.compile(
    r"\b(?:(?:around|round) you|(?:beneath|under) your (?:feet|boots)|over your head|through your boots|"
    r"where you stand|your (?:voice echoes|skiff rocks against)|(?:shines|gleams) under your lantern|"
    r"(?:streets?|lanes?)\b[^.!?]{0,100}\bopen into)\b|"
    r"^(?:under|within|inside)\b[^.!?]{0,100},\s+the (?:air|light|floor|walls)\b|"
    r"^from\b[^.!?]{0,100},[^.!?]{0,100}\bfills your view\b", re.I)
DIRECTIONS = re.compile(
    r"\b(?:points?|gestures?|nods?|motions?|signals?|indicates?|directs?)\b[^.!?;]*"
    r"\b(?:towards?|to|at|along|down|up|in the direction of)\b|"
    r"\b(?:leading|leads?)\s+(?:towards?|into|to)\b|"
    r"\b(?:lets?|allows?|permits?|invites?|tells?|asks?|expects?)\s+(?:you|the party)\s+(?:to\s+)?"
    r"(?:enter|leave|step|go|pass|continue|cross)\b", re.I)
CONTACT = re.compile(r"\b(?:say\w*|speak\w*|ask\w*|talk\w*|address\w*|greet\w*|answer\w*|"
                     r"repl\w*|call\w*|inquir\w*)\b", re.I)
CLOSE = re.compile(r"\b(?:goodbye|farewell|conversat\w* ends?|"
                   r"walk\w* away|leave\w*|departs?|ends? the conversation)\b", re.I)


def label_key(value):
    return re.sub(r"^(?:an?|the)\s+", "", value.casefold().strip())


def exact_offset(text, quote):
    words = quote.split()
    if not words:
        return None
    match = re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)", text, re.I)
    return match.start() if match else None


def checked_quote(gm, value):
    if not isinstance(value, str) or not 1 <= len(value) <= 250:
        return None
    span = evidence_span(gm, value)
    offset = exact_offset(gm, value)
    if not span or offset is None:
        return None
    end = offset + len(re.match(r"\s+".join(map(re.escape, value.split())), gm[offset:], re.I)[0])
    if any(offset < speech.end() and end > speech.start() for speech in SPEECH.finditer(gm)):
        return None
    if any(pattern.search(span[1]) for pattern in (ASSUMPTION, PAST, RUMOUR, NONACTUAL)):
        return None
    return span[0], span[1], offset


def arrival_evidence(sentence):
    """Require completed party movement or a directly experienced setting."""
    return bool(not any(pattern.search(sentence) for pattern in
                        (REPORTED, NEGATED, APPROACH_ONLY, BLOCK, BLOCKED_TRAVERSAL, DIRECTIONS))
                and (PLAYER_MOVED.search(sentence) or PLAYER_PRESENT.search(sentence)))


def direct_introduction(gm, value, speaker):
    """The speech act is evidence of contact even when its words are dialogue."""
    if not isinstance(value, str) or not 1 <= len(value) <= 250 or exact_offset(gm, value) is None:
        return False
    for quote in DIALOGUE.finditer(value):
        attribution = value[:quote.start()].strip(" ,:")
        if not checked_quote(gm, attribution) or not CONTACT.search(attribution):
            continue
        if re.search(r"\b(?:i am|i['’]m|my name is|call me)\s+" + re.escape(label_key(speaker)) + r"(?!\w)",
                     quote[0], re.I):
            return True
    return False


def saved_introduction(gm, speaker):
    """Find literal self-identification if the supplied quote combined two speech acts."""
    for quote in DIALOGUE.finditer(gm):
        if not re.search(r"\b(?:i am|i['’]m|my name is|call me)\s+" + re.escape(label_key(speaker)) + r"(?!\w)",
                         quote[0], re.I):
            continue
        prefix = gm[max(0, quote.start() - 150):quote.start()]
        attribution = re.search(
            r"\b(?:he|she|they)\s+(?:says?|asks?|replies|adds?|continues?)\b[^.!?\n\"“”]{0,80}[.!?,:]?\s*$",
            prefix, re.I,
        )
        if attribution and checked_quote(gm, attribution[0].strip(" .,?!:")):
            proof = attribution[0] + quote[0]
            if len(proof) <= 250:
                return proof
    return ""


def validate_scene(gm, metadata):
    """Treat the narrator's structured classification as a proposal with literal proof."""
    if not isinstance(metadata, dict):
        return {}
    accepted = {}
    kind = metadata.get("movement")
    target = metadata.get("destination")
    proof = checked_quote(gm, metadata.get("movement_evidence"))
    if kind in ("arrival", "departure", "blocked") and proof:
        quote, sentence, offset = proof
        actor = metadata.get("_player_actor")
        # Interpret the known bound character as the party subject without
        # changing the literal narration, selected quote or saved offsets.
        subject = re.compile(r"^\s*" + re.escape(actor.strip()) + r"(?![\w'’])",re.I) if (
            isinstance(actor,str) and 1 <= len(actor.strip()) <= 100) else None
        evidence_sentence = subject.sub("You",sentence,count=1) if subject else sentence
        evidence_quote = subject.sub("You",quote,count=1) if subject else quote
        if not REPORTED.search(sentence):
            if (kind == "arrival" and location_label(target)
                    and contains(quote, label_key(target)) and arrival_evidence(evidence_sentence)
                    and not re.match(r"^(?:before|towards?|you|the party)\b", target.strip(), re.I)
                    and (not DEPARTURE.search(evidence_quote) or PLAYER_MOVED.search(evidence_quote))):
                accepted.update(movement=kind, destination=grounded_label(target, quote), movement_evidence=quote, offset=offset)
            elif (kind == "departure" and PARTY_DEPARTURE.search(evidence_quote)
                  and not DIRECTIONS.search(sentence)
                  and not NEGATED.search(sentence)
                  and not re.search(r"\b(?:before|until|unless|without)\s+(?:you|the party)\s+"
                                    r"(?:leave|depart|exit|step out|walk out)\b", sentence, re.I)):
                accepted.update(movement=kind, destination="", movement_evidence=quote, offset=offset)
            elif kind == "blocked" and (BLOCK.search(sentence) or BLOCKED_TRAVERSAL.search(sentence)):
                accepted.update(movement=kind, destination="", movement_evidence=quote, offset=offset)
    conversation = metadata.get("conversation")
    speaker = metadata.get("speaker")
    proof = checked_quote(gm, metadata.get("conversation_evidence"))
    if proof:
        quote, sentence, offset = proof
        nearby_speech = bool(re.match(r'\s*[.!?,:]?\s*["“]', gm[offset + len(quote):]))
        if (conversation == "focus" and isinstance(speaker, str) and 1 <= len(speaker.strip()) <= 100
                and contains(quote, label_key(speaker)) and PARTY.search(sentence)
                and (CONTACT.search(sentence) or nearby_speech) and not NEGATED.search(sentence)):
            accepted.update(conversation="focus", speaker=speaker.strip(), conversation_evidence=quote)
        elif conversation == "close" and CLOSE.search(quote) and not NEGATED.search(sentence):
            accepted.update(conversation="close", speaker="", conversation_evidence=quote)
    if "conversation" not in accepted and conversation == "focus" and isinstance(speaker, str) and 1 <= len(speaker.strip()) <= 100:
        proposed = metadata.get("conversation_evidence")
        proof = proposed if direct_introduction(gm, proposed, speaker) else saved_introduction(gm, speaker)
        if proof:
            accepted.update(conversation="focus", speaker=speaker.strip(), conversation_evidence=proof)
    return accepted


SPEECH = re.compile(r"""(?<!\w)'(?:\\.|[^'\\]|(?<=\w)'(?=\w))*?'(?!\w)|"(?:\\.|[^"\\])*"|“[^”]*”|‘(?:[^’]|(?<=\w)’(?=\w))*?’(?!\w)""")
PERSON_NAME = r"[A-Z][\w'’.-]*(?:[ \t]+[A-Z][\w'’.-]*){0,4}?"
INTRO = re.compile(
    r"(?:^|[.!?;]\s+)(?i:(?:name['’]s|my name is|call me|i am|i['’]m|i go by|you can call me))"
    r"\s+(" + PERSON_NAME + r")(?=[,.!?;]|$)"
)
TITLE = re.compile(r"^(?:Captain|Commander|General|Admiral|Sergeant|Lieutenant|Lady|Lord|Sir|Dame|Doctor|Professor)\s+", re.I)
SPEAKER_TAG = re.compile(
    r"^\s*[,]?\s*((?i:he|she|they|(?:the|an?) [\w -]{1,60}?)|" + PERSON_NAME + r")\s+"
    r"(?i:says?|repl(?:y|ies)|answers?|adds?|continues?|repeats?|mutters?|growls?|grunts?)\b"
)
INTRO_LEAD = re.compile(r"\b(?:he|she|they|the [\w -]+?)\s+(?:says?|replies|answers?|adds?|"
                        r"mutters?|growls?|grunts?|speaks?)\b[^.!?\n]{0,80}[.!?,:]?\s*$", re.I)
ON_FOOT = re.compile(r"(?:^|(?<=[.!?\n]))\s*(you (?:step|walk|climb)(?: out)? onto ([^,.!?:;]+))", re.I)
ADDRESSED_ROLE = re.compile(
    r"\b((?:an?|the) [\w -]{1,60}?) (?:leans?|steps?|turns?|looks?|peers?|walks?|calls?)\b[^.!?]*\b(?:at|to|toward) you\b",
    re.I,
)


SPEAKER_ACTION = re.compile(
    r"^((?i:(?:the|an?) [\w -]{1,60}?|he|she|they)|" + PERSON_NAME + r")\s+"
    r"(?i:says?|asks?|replies|answers?|adds?|mutters?|growls?|grunts?|speaks?|calls?|greets?|"
    r"nods?|smiles?|grins?|leans?|sets?|looks?|turns?|waves?|extends?|offers?|steps?)\b"
)
DIRECT_NAMED = re.compile(
    r"^(" + PERSON_NAME + r")\s+(?i:greets?|addresses|approaches|calls? to|speaks? to|"
    r"offers? (?:a|his|her|their) hand to)\s+(?i:you|the party)\b"
)
PRESENTED = re.compile(r"\b(?i:introduces)\s+(" + PERSON_NAME + r")\s+(?i:to you|to the party)\b")
ALIAS = re.compile(r"(?i:\b(?:call me|i go by|you can call me|also known as)\s+)(" + PERSON_NAME + r")(?=[,.!?;]|$)")
UNSAFE_ATTRIBUTION = (ASSUMPTION, PAST, RUMOUR, NONACTUAL, NEGATED)


@dataclass(frozen=True)
class Introduction:
    name: str
    aliases: tuple
    evidence: str
    role: str = ""


def named_introduction(player, gm):
    """Find one participant introduced by attributed speech or confirmed contact."""
    interaction = bool(re.search(r"\b(?:ask\w*|introduc\w*|greet\w*|speak\w*|talk\w*|answer\w*|"
                                 r"approach\w*|respond\w*|repl\w*)\b", player, re.I))
    names = {}
    prose = SPEECH.sub(lambda match: "\n" * len(match[0]), gm)
    for action in re.split(r"(?<=[.!?;])\s+|\n+", prose):
        contact = DIRECT_NAMED.match(action.strip()) or PRESENTED.search(action)
        if contact and not any(pattern.search(action) for pattern in UNSAFE_ATTRIBUTION):
            spoken = contact[1]
            canonical = TITLE.sub("", spoken)
            names[canonical.casefold()] = Introduction(canonical, (spoken,), action.strip())
    for quote in SPEECH.finditer(gm):
        dialogue = quote[0][1:-1]
        intro = INTRO.search(dialogue)
        tag = SPEAKER_TAG.match(gm[quote.end():])
        if not intro:
            if (tag and tag[1].casefold() not in {"he", "she", "they"}
                    and re.fullmatch(PERSON_NAME, tag[1]) and PARTY.search(dialogue)):
                spoken = tag[1]
                canonical = TITLE.sub("", spoken)
                proof = gm[quote.start():quote.end() + tag.end()]
                names.setdefault(canonical.casefold(), Introduction(canonical, (spoken,), proof))
            continue
        prefix = gm[max(0, quote.start()-260):quote.start()]
        lead = INTRO_LEAD.search(prefix)
        prior_prose = prose[max(0, quote.start()-260):quote.start()]
        last_clause = re.split(r"(?<=[.!?;])\s+|\n+", prior_prose.strip())[-1]
        following = re.split(r"[.!?\n]", gm[quote.end():quote.end()+100], maxsplit=1)[0]
        actor = SPEAKER_ACTION.match(last_clause)
        if any(pattern.search(last_clause) for pattern in UNSAFE_ATTRIBUTION):
            continue
        if not (tag or lead or actor) or not (
            interaction or PARTY.search(last_clause) or PARTY.search(dialogue) or (tag and PARTY.search(following))
            or re.search(r"\b(?:welcome|travell?er|stranger|friend)\b", dialogue, re.I)
        ):
            continue
        spoken = intro[1].rstrip(".")
        canonical = TITLE.sub("", spoken)
        if not canonical or len(spoken) > 90:
            continue
        subject = tag[1] if tag else actor[1] if actor else ""
        role = subject if re.match(r"^(?:an?|the)\s", subject, re.I) else ""
        start = quote.start() - len(prior_prose) + prior_prose.rfind(last_clause) if actor else quote.start()
        proof = gm[start:quote.end() + (tag.end() if tag else 0)]
        aliases = tuple(dict.fromkeys([spoken, *(alias[1].rstrip(".") for alias in ALIAS.finditer(dialogue))]))
        key = canonical.casefold()
        previous = names.get(key)
        if previous and previous.role and role and label_key(previous.role) != label_key(role):
            return None
        names[key] = Introduction(canonical, aliases, proof, role)
    return next(iter(names.values())) if len(names) == 1 else None


def corroborate_scene(gm, accepted):
    """Recover literal actions when structured fields are missing or unsupported."""
    recovered = {}
    narration = SPEECH.sub(lambda match: " " * len(match[0]), gm)
    if "movement" not in accepted:
        for match in ON_FOOT.finditer(narration):
            proof = checked_quote(gm, match[1].rstrip())
            target = location_phrase(match[2])
            if proof and target and arrival_evidence(proof[1]):
                recovered.update(movement="arrival", destination=target, movement_evidence=proof[0], offset=match.start(1))
    if "conversation" in accepted:
        return recovered
    for quote in SPEECH.finditer(gm):
        prefix = narration[max(0, quote.start()-240):quote.start()]
        intro = INTRO.match(quote[0][1:-1])
        attribution = re.split(r"[.!?]\s+", prefix.strip().rstrip(".!?"))[-1]
        if intro and PARTY.search(prefix) and not any(
            pattern.search(attribution) for pattern in (ASSUMPTION, PAST, RUMOUR, NONACTUAL, NEGATED)
        ):
            recovered.update(conversation="focus", speaker=intro[1], conversation_evidence=quote[0])
        else:
            for role in ADDRESSED_ROLE.finditer(prefix):
                if checked_quote(gm, role[0]):
                    recovered.update(conversation="focus", speaker=role[1], conversation_evidence=role[0])
    return recovered
