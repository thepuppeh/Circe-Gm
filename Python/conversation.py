# SPDX-License-Identifier: AGPL-3.0-only
"""Ground dialogue turns in the active scene without adjudicating actions."""
import re

from scene_protocol import SPEECH


INFORMATION = re.compile(r"^(?:(?:and|but|so|then)\s+)?(?:what|which|who|whose|whom|where|when|why|how)\b", re.I)
ELLIPTICAL = re.compile(r"^(?:and then|then what|such as|about what|how so|meaning)$", re.I)
SPEECH_ACT = re.compile(
    r"^(?:i|we)\s+(?:(?:politely|quietly|respectfully)\s+)?(?:ask|say to|reply to|tell)\s+"
    r"(?P<target>[\w'’ -]+?)\s*[:,]?\s*(?=[\"“‘']|(?:what|which|who|where|when|why|how)\b)",
    re.I,
)
SPEECH_INTRO = re.compile(r"^(?:i|we)\s+(?:ask|reply|say|respond|answer)\s*[:,]\s*", re.I)
MEANINGFUL_ACT = re.compile(
    r"\b(?:i|we)\s+(?:(?:will|can|could)\s+)?(?:threaten|blackmail|bribe|bluff|lie|coerce|attack|"
    r"draw|strike|slip|steal|shove|grab|offer|promise)\b|\b(?:and (?:then )?(?:draw|snatch|grab|strike|"
    r"force|steal|shove|bribe|threaten)|you (?:must|have to|need to|will) (?:let|give|allow|tell|hand)|"
    r"or else|unless you|"
    r"how about (?:letting|giving|allowing)|why (?:won't|can't|don’t|don't) you (?:let|give|allow))\b",
    re.I,
)
SMALL_TALK = re.compile(r"^(?:hello|hi|hey|greetings|good (?:morning|evening|afternoon)|"
                        r"thanks|thank you|i (?:see|understand)|all right|very well)\b", re.I)
PARTING = re.compile(r"^(?:(?:i|we)\s+(?:say goodbye|bid farewell|end (?:the |our )?conversation)|"
                     r"goodbye|farewell)$", re.I)
SPOKEN_STATEMENT = re.compile(r"^(?:i|we|you|it|that|this|there|they)\b", re.I)
CLAUSE_BOUNDARY = re.compile(r"(?<=[.!?;])[\"”’']?\s+(?=[\"“‘'\w])|\n+")
CONNECTIVE = re.compile(r"^(?:(?:and|or|but|so|then)\s+)+", re.I)
HYPOTHETICAL = re.compile(r"^(?:maybe\s+if|what if|suppose|imagine|(?:just\s+)?kidding)\b", re.I)
QUESTION = re.compile(r"^(?:is|are|am|was|were|do|does|did|have|has|had|can|could|would|will|should|"
                      r"isn['’]t|aren['’]t|don['’]t|didn['’]t|wouldn['’]t|oh|really)\b", re.I)
REACTION = re.compile(r"^(?:oh|well|right|really|sure)[,!]\s*(?:how\s+)?(?:brilliant|lovely|great|"
                      r"wonderful|perfect|charming|impressive|helpful|convenient|surprising)$", re.I)
# A concrete request for someone to act can carry stakes even when phrased as a question.
REQUEST = re.compile(r"^(?:please\b|(?:can|could|would|will) you (?:please )?(?:let|give|allow|lend|hand|"
                     r"open|unlock|release|waive|make|look|keep|pass|sell|lower)\b)", re.I)
COMPOUND_ACTION = re.compile(r"\b(?:and then|then i|before i|while i|and i|and|while)\s+"
                             r"(?:i\s+)?(?:try\b|attempt\b|climb\b|jump\b|sneak\b|pick\b|"
                             r"search\b|open\b|unlock\b|drink\b|cast\b|run\b|push\b|leave\b|follow\b)", re.I)
ATTRIBUTION = r"(?:says?|asks?|replies|answers?|tells?|adds?|whispers?|murmurs?|mutters?|explains?|warns?)"
REFERENCE = re.compile(r"^(?:him|her|them|you|the (?:speaker|npc))$", re.I)


def dialogue(text):
    """Return an utterance only if all its parts can go straight to narration."""
    text = text.strip()
    act = SPEECH_ACT.match(text)
    target = act["target"].strip() if act else ""
    intro = SPEECH_INTRO.match(text)
    utterance = text[act.end():].strip() if act else text[intro.end():].strip() if intro else text
    quoted = SPEECH.fullmatch(utterance.rstrip(".!?").strip())
    if quoted:
        utterance = quoted[0][1:-1].strip()
    parts = [part.strip() for part in CLAUSE_BOUNDARY.split(utterance) if part.strip()]
    if not parts or not all(conversational_part(part, bool(quoted or (index == 0 and (act or intro))))
                            for index, part in enumerate(parts)):
        return None
    return {"utterance":utterance, "target":target}


def conversational_part(part, spoken):
    core = part.strip(" \"“”‘’").rstrip(".!?;").strip()
    if ELLIPTICAL.fullmatch(core) or PARTING.fullmatch(core):
        return True
    core = CONNECTIVE.sub("", core)
    if MEANINGFUL_ACT.search(core) or COMPOUND_ACTION.search(core) or REQUEST.match(core):
        return False
    return bool(INFORMATION.match(core) or SMALL_TALK.fullmatch(core) or HYPOTHETICAL.match(core)
                or REACTION.fullmatch(core)
                or ("?" in part[-3:] and QUESTION.match(core))
                or (spoken and (SMALL_TALK.match(core) or SPOKEN_STATEMENT.match(core))))


def attempted_clause(text):
    """Isolate a single explicit action after dialogue for deterministic checks."""
    parts = CLAUSE_BOUNDARY.split(text.strip())
    if len(parts) < 2 or not dialogue(parts[0]):
        return text
    # Keep quote boundaries intact so character speech cannot become an action.
    quoted = list(SPEECH.finditer(text))
    last = parts[-1].strip()
    start = text.rfind(last)
    if (re.match(r"^(?:i|we)\s+", last, re.I) and not dialogue(last)
            and all(dialogue(part) for part in parts[1:-1])
            and not any(quote.start() <= start < quote.end() for quote in quoted)):
        return last
    return text


def parting(text):
    speech = dialogue(text)
    return bool(speech and PARTING.fullmatch(speech["utterance"].strip().rstrip(".!?")))


def conversation_topic(history, partner, other_names=(), *, allow_pronouns=True):
    if not partner:
        return ""
    name = re.escape(partner)
    other_names = tuple(other_names)
    for turn in reversed(history):
        gm = turn.get("gm", "")
        spoken = dialogue(turn.get("player", ""))
        same_thread = spoken and (not spoken["target"] or REFERENCE.fullmatch(spoken["target"]))
        no_other = not any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", gm, re.I) for name in other_names)
        speaker = rf"(?:{name}|he|she|they)" if allow_pronouns and same_thread and no_other else name
        quotes = list(SPEECH.finditer(gm))
        for quote in reversed(quotes):
            lead = gm[max(0, quote.start()-150):quote.start()]
            tail = gm[quote.end():quote.end()+80]
            before = re.search(
                rf"\b{speaker}\s+([^.!?\n\"”]{{0,85}}?)\b{ATTRIBUTION}\b[^.!?\n\"”]{{0,30}}$", lead, re.I)
            if before and any(re.search(rf"(?<!\w){re.escape(other)}(?!\w)", before[1], re.I)
                              for other in other_names):
                before = None
            after = not quote[0][1:-1].rstrip().endswith(".") and re.match(
                rf"[ \t*,]*{speaker}\s+{ATTRIBUTION}\b", tail, re.I)
            if before or after:
                return quote[0][1:-1].strip()[:280]
        # A reported speech act can carry the subject without a literal quote.
        match = re.search(rf"\b{name}\s+{ATTRIBUTION}\b\s+(?:that\s+)?([^.!?]{{4,280}})", gm, re.I)
        if match:
            return match[1].strip()
        # A reply can open with a speaker's action followed by a quote, with
        # no speech verb. Require the addressed speaker to be the only named
        # NPC and introduce the quote at the start of the response.
        addressed = spoken and (spoken["target"].casefold() == partner.casefold() or (allow_pronouns and same_thread))
        if addressed and no_other and quotes:
            lead = gm[:quotes[0].start()]
            if re.fullmatch(rf"\s*\**{speaker}\s+[^.!?\n]{{1,120}}[.,:]\**\s*", lead, re.I):
                return quotes[0][0][1:-1].strip()[:280]
    return ""


def dialogue_context(text, scene, aliases=None):
    scene = scene or {}
    active = scene.get("conversation", [])
    available = {name.casefold():name for name in (*scene.get("actors", []), *active)}
    available.update(aliases or {})
    if scene.get("in_transit"):
        return None
    address = ""
    for label, name in sorted(available.items(), key=lambda item: -len(item[0])):
        vocative = re.match(rf"^\s*[\"“]?{re.escape(label)},\s*", text, re.I)
        if vocative:
            address = name
            text = text[:vocative.start()] + text[vocative.end():].strip().rstrip('\"”')
            break
    speech = dialogue(text)
    if not speech:
        return None
    target = speech["target"]
    partner = address
    if not partner and target and not REFERENCE.fullmatch(target):
        partner = available.get(target.casefold(), "")
        if not partner:
            return None
    elif not partner and len(active) == 1:
        partner = active[0]
    if not partner:
        return None
    topic = scene.get("conversation_topic", "") if active == [partner] else ""
    return {**speech, "partner":partner, "topic":topic or conversation_topic(
        scene.get("history", []), partner, (name for name in scene.get("actors", []) if name != partner),
        allow_pronouns=active == [partner])}
