"""Durable, deterministic scene projection from saved campaign exchanges."""
import re
import json
from dataclasses import dataclass

from location_labels import MAX_LOCATION_LABEL, location_label as clean_location_label, location_phrase
from memory_evidence import ASSUMPTION, CONTACT, DIALOGUE, NEGATED, PAST, RUMOUR, classify_span, contains, evidence_span, flattened
from memory_retrieval import setting_int
from scene_protocol import (BLOCKED_TRAVERSAL, DIRECTIONS, PARTY_DEPARTURE, SPEECH, arrival_evidence,
                            corroborate_scene, exact_offset, validate_scene)
from conversation import REFERENCE, conversation_topic, dialogue as player_dialogue, parting


SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS campaign_scenes(
    id INTEGER PRIMARY KEY,
    campaign TEXT NOT NULL, location TEXT NOT NULL DEFAULT '',
    started_turn INTEGER NOT NULL, last_turn INTEGER NOT NULL,
    ended_turn INTEGER, step INTEGER NOT NULL DEFAULT 0, in_transit INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS campaign_current_scene
    ON campaign_scenes(campaign) WHERE ended_turn IS NULL;
CREATE TABLE IF NOT EXISTS campaign_scene_turns(
    turn_id INTEGER PRIMARY KEY, scene_id INTEGER NOT NULL, step INTEGER NOT NULL,
    gm_offset INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS campaign_scene_history
    ON campaign_scene_turns(scene_id,step DESC);
CREATE TABLE IF NOT EXISTS campaign_scene_updates(
    turn_id INTEGER PRIMARY KEY, intent TEXT NOT NULL, movement TEXT NOT NULL,
    destination TEXT NOT NULL, evidence TEXT NOT NULL, gm_offset INTEGER NOT NULL,
    observations TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS campaign_scene_signals(
    turn_id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS campaign_scene_focus(
    scene_id INTEGER PRIMARY KEY, turn_id INTEGER NOT NULL, step INTEGER NOT NULL,
    speaker TEXT NOT NULL, evidence TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS campaign_scene_actors(
    scene_id INTEGER NOT NULL, entity_id INTEGER NOT NULL, present INTEGER NOT NULL,
    last_turn INTEGER NOT NULL, conversation_step INTEGER,
    PRIMARY KEY(scene_id,entity_id));
CREATE TABLE IF NOT EXISTS campaign_open_events(
    id INTEGER PRIMARY KEY, campaign TEXT NOT NULL, scene_id INTEGER NOT NULL,
    topic TEXT NOT NULL, source_turn INTEGER NOT NULL, evidence TEXT NOT NULL,
    resolved_turn INTEGER, resolution_evidence TEXT,
    UNIQUE(scene_id,topic,source_turn));
CREATE INDEX IF NOT EXISTS campaign_open_events_current
    ON campaign_open_events(campaign,scene_id,resolved_turn);
CREATE INDEX IF NOT EXISTS campaign_open_events_recent
    ON campaign_open_events(campaign,source_turn DESC,id) WHERE resolved_turn IS NULL;
CREATE INDEX IF NOT EXISTS campaign_open_events_scene_recent
    ON campaign_open_events(campaign,scene_id,source_turn DESC,id) WHERE resolved_turn IS NULL;
"""

ARRIVAL = re.compile(
    r"\b(?:you|the party) (?:finally |then |now )?"
    r"(?:arrive (?:at|in)|enter|reach(?!\s+(?:up|down|out|in|over|forward|back|across|towards?)\b)|"
    r"step into|find (?:yourself|yourselves) in|return to|make it to)\s+([^.!?;:“”\"]+)",
    re.I,
)
TRAVEL = re.compile(
    r"(?:^\s*(?:(?:after|having)\b[^.!?;]+?,\s*)?(?:i|we)\s+|\b(?:and|then)\s+(?:(?:i|we)\s+)?)"
    r"(?:(?:plan|intend|try) to\s+)?"
    r"(?:go (?:to|into)|head (?:for|to|towards?)|travel to|walk (?:to|over to|into|towards?)|return to|enter|"
    r"leave [^.?!;]+? for|set out for|make (?:my|our) way to)\s+([^.!?;]+)",
    re.I,
)
THRESHOLD = re.compile(r"\b(?:you (?:push|pull) open [^.?!;]{0,80}\b(?:door|gate)|"
                       r"you (?:cross|step over) the threshold)\b", re.I)
INTERIOR = re.compile(r"^\s*(?:inside|once inside|within)\b", re.I)
ENTRY_ORDER = re.compile(r"\byou enter (?:first|next|last)\b", re.I)
INTERIOR_DESCRIPTION = re.compile(
    r"^(?:the|an?) (?:[\w'-]+ ){0,5}(?:room|chamber|hall|suite|floor|landing|corridor)"
    r"(?:(?:,?\s+)(?:on|in|inside|within|of|at)\s+[^.!?;]+?)?"
    r"(?=\s+(?:is|looks|feels|smells|contains|has|holds|stretches)\b)", re.I
)
CROSSES_INSIDE = re.compile(
    r"\b(?:you|the party)\s+(?:(?:(?!watch\b|see\b|hear\b|let\b|wait\b|tell\b)[^.!?;]){1,75}\band\s+)?"
    r"(?:step|walk)s? inside\b", re.I
)
NUMBERED_ROOM = re.compile(r"\b(?:room|suite|chamber)\s+\d+[A-Z]?\b", re.I)
REVEALED_ROOM = re.compile(
    r"\b(?:reveals?|revealing|opens? (?:on|onto|into))\s+"
    r"((?:the|an?) (?:[\w'-]+ ){0,8}(?:room|suite|chamber)\b[^.!?;]*)", re.I
)
FLOOR_LABEL = re.compile(r"\bfloor\b", re.I)
INTRODUCTION = re.compile(r"^[\"“]\s*(?:my name is|(?:the )?name['’]s|i am|i['’]m|call me)\s+", re.I)
INTRO_TAG = re.compile(r"^\s*[,]?\s*(?:he|she|they|the [\w -]+?)\s+introduc\w+\s+"
                       r"(?:himself|herself|themself|themselves)\b", re.I)
PRESENT = re.compile(r"\b(?:is here|are here|accompan\w+|joins? you|stands? (?:here|nearby|beside)|"
                     r"waits? (?:here|nearby|beside|at)|sits? (?:here|nearby|beside)|"
                     r"greets? you|welcomes? you|nods? (?:at|to) you|smiles? at you|waves? (?:at|to) you|approaches? you|steps? forward|"
                     r"answers?|replies|speaks?|says|asks?|offers?|warns?|explains?|adds?|continues?|whispers?|murmurs?|mutters?)\b", re.I)
DEPARTS = re.compile(r"\b(?:leaves?|departs?|walks? away|heads? out|exits?|disappears?)\b", re.I)
CONVERSATION = re.compile(r"\b(?:speak\w*|talk\w*|ask\w*|answers?|replies|say\w*|greet\w*|tells?|"
                          r"warns?|explains?|adds?|continues?|whispers?|murmurs?|mutters?)\b", re.I)
END_CONVERSATION = re.compile(r"\b(?:end (?:the |our )?conversation|(?:say|bid) farewell|say goodbye)\b", re.I)


def conversation_ended(player):
    return bool(END_CONVERSATION.search(player) or parting(player))
THIRD_PARTY = re.compile(r"\b(?:about|regarding|mentions?|speaks? of|news of)\s+(?:the\s+)?$", re.I)
NEEDS = re.compile(r"\b(?:you|the party)\s+(?:still need(?:s)? to|must still|have yet to|has yet to)"
                   r"\s+(?:recover|find|deliver|rescue|return|locate|secure|investigate|open|retrieve|repair)\s+(.+)", re.I)
UNRESOLVED = re.compile(r"^(.+?)\s+(?:still\s+)?remains?\s+(?:missing|unresolved|unfinished|open)\b", re.I)
RESOLVED = re.compile(r"\b(?:you|the party)\s+(?:finally\s+|successfully\s+|have\s+)?"
                      r"(?:recover\w*|found|finds?|deliver\w*|rescu\w*|return\w*|locat\w*|retriev\w*|repair\w*|"
                      r"secur\w*|open\w*|resolv\w*)\s+|\b(?:is|has been)\s+(?:resolved|recovered|found|delivered|rescued)\b", re.I)
OOC = re.compile(r"^\s*\([\s\S]*\)\s*$")
CONDITIONAL = re.compile(r"\b(?:if|would|could|might|try to|intend to|plan to)\b", re.I)
PLAYER_HYPOTHETICAL = re.compile(r"\b(?:if|would|could|might|maybe|imagine|assuming|suppose)\b", re.I)
ON_ROUTE = re.compile(r"\b(?:you|the party)\s+(?:continue\w*\s+(?:walking|riding|rowing|sailing)|"
                      r"walk\w*|rid(?:e|es|ing)|row\w*|sail\w*|travel\w*)\s+"
                      r"(?:along|down|up|across)\s+(?:the |a )?(?:[\w'-]+ ){0,4}"
                      r"(?:road|trail|path|river|channel|passage|route)\b", re.I)
ARRIVED = re.compile(r"\b(?:arriv\w*|reach\w*|enter\w*|step\w* (?:inside|into|through|past)|"
                     r"find (?:yourself|yourselves) (?:among|amid|inside|in|at)|"
                     r"(?:open|opens) (?:up )?around you|(?:now|finally) (?:at|in|among)|"
                     r"your (?:journey|walk|route) ends)\b", re.I)
MOVEMENT_ATTEMPT = re.compile(
    r"(?:\b(?:i|we)\s+|\b(?:and|then)\s+)(?:(?:try|attempt) to\s+)?"
    r"(?:go|head|walk|step|enter|leave|depart|exit|travel|follow|return|retrac\w*|make (?:for|my way|our way)|"
    r"cross|climb|row|sail|ride|run|rush|move|press on|advance|continue|keep (?:walking|going|riding|rowing|sailing)|set (?:off|out)|start out|"
    r"push off|cut through|take (?:the|a|another) (?:shortcut|route|road|path|tunnel)|"
    r"try\s+[^.!?;]*\b(?:gate|door|bridge|path)|open\s+[^.!?;]*\bdoor|slip out|approach)\b", re.I)
DEFERRED_MOVEMENT = re.compile(r"\b(?:plan|intend|aim) to\b", re.I)
INQUIRY = re.compile(r"^\s*(?:i|we)\s+(?:ask|inquire|wonder|look for directions)\b", re.I)


@dataclass(frozen=True)
class SceneUpdate:
    intent: str = ""
    movement: str = "none"
    destination: str = ""
    evidence: str = ""
    offset: int = 0


def sentences(text):
    return [piece.strip() for piece in re.findall(r"[^.!?;\n]+[.!?;]*", text) if piece.strip()]


def place_name(text):
    return flattened(text).strip(" .,!?:;")[:MAX_LOCATION_LABEL]


def place_key(text):
    return re.sub(r"^(?:the|a|an)\s+", "", place_name(text).casefold())


def topic_name(text):
    topic = re.split(r"\s+(?:before|while|because|so that|by the time)\s+|[,.;!?]", text, maxsplit=1, flags=re.I)[0]
    return re.sub(r"^(?:the|a|an)\s+", "", topic.strip(), flags=re.I)[:110].strip()


def trusted(text, fragment):
    span = evidence_span(text, fragment)
    return bool(span and classify_span(span[1], span[2]) == "observed"
                and not (NEGATED.search(span[1]) or PAST.search(span[1]) or CONDITIONAL.search(span[1])))


def travel_destination(player):
    if OOC.fullmatch(player):
        return ""
    travel = TRAVEL.search(player)
    if (not travel or PLAYER_HYPOTHETICAL.search(player[:travel.end()]) or NEGATED.search(player[:travel.end()])
            or any(travel.start() < quote.end() and travel.end() > quote.start() for quote in DIALOGUE.finditer(player))):
        return ""
    return place_name(re.split(r"\s+(?:and (?:then\s+)?(?:approach|greet|ask|talk|speak|look|sit|head|walk|go|wait)\b|before\b|to (?:meet|find|talk|speak|ask|watch|see|buy|look)\b)|,",
                               travel[1], maxsplit=1, flags=re.I)[0])


def departure_intent(player):
    return bool(re.match(r"\s*(?:i|we)\s+(?:leave|depart|exit|step out|walk out|head out)\b", player, re.I)
                and not (PLAYER_HYPOTHETICAL.search(player) or NEGATED.search(player)))


def movement_attempt(player):
    prose = SPEECH.sub(" ", player)
    for clause in sentences(prose):
        attempt = MOVEMENT_ATTEMPT.search(clause)
        if attempt and not any(pattern.search(clause[:attempt.end()]) for pattern in
                               (PLAYER_HYPOTHETICAL, NEGATED, DEFERRED_MOVEMENT)):
            return True
    return False


def movement_allowed(player, opening):
    return movement_attempt(player) or (opening and not (
        OOC.fullmatch(player) or PLAYER_HYPOTHETICAL.search(player) or DEFERRED_MOVEMENT.search(player)
        or INQUIRY.search(player) or player_dialogue(player)))


class SceneStore:
    def __init__(self, connect):
        self.connect = connect
        with connect() as db:
            db.executescript(SCHEMA)
            if "gm_offset" not in {row["name"] for row in db.execute("PRAGMA table_info(campaign_scene_turns)")}:
                db.execute("ALTER TABLE campaign_scene_turns ADD COLUMN gm_offset INTEGER NOT NULL DEFAULT 0")
            if "in_transit" not in {row["name"] for row in db.execute("PRAGMA table_info(campaign_scenes)")}:
                db.execute("ALTER TABLE campaign_scenes ADD COLUMN in_transit INTEGER NOT NULL DEFAULT 0")
                db.execute("""
                    UPDATE campaign_scenes SET in_transit=1 WHERE location='' AND EXISTS(
                        SELECT 1 FROM campaign_scene_updates u WHERE u.turn_id=started_turn AND u.movement='departure'
                    )
                """)
            for scene in db.execute("SELECT campaign,last_turn FROM campaign_scenes WHERE ended_turn IS NULL").fetchall():
                self.reconcile(db, scene["campaign"], scene["last_turn"], startup=True)

    def labels(self, db, campaign):
        rows = db.execute("""
            SELECT e.id,e.name,e.category,e.name AS label FROM entities e WHERE e.campaign=?
            AND e.category IN ('npc','location') AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
            UNION ALL
            SELECT e.id,e.name,e.category,a.alias FROM entities e JOIN aliases a ON a.entity_id=e.id
            WHERE e.campaign=? AND e.category IN ('npc','location')
            AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
        """, (campaign, campaign)).fetchall()
        catalog = {}
        for row in rows:
            key = row["label"].casefold()
            catalog.setdefault(key, set()).add((row["id"], row["name"], row["category"]))
        return catalog

    def mentions(self, text, catalog, category):
        if not catalog or not text:
            return []
        pattern = r"(?<!\w)(?:" + "|".join(re.escape(label) for label in sorted(catalog, key=len, reverse=True)) + r")(?!\w)"
        matches = []
        for match in re.finditer(pattern, text, re.I):
            candidates = [row for row in catalog.get(match[0].casefold(), ()) if row[2] == category]
            if len(candidates) == 1:
                matches.append((candidates[0], match.start(), match.end()))
        return matches

    def arrival(self, gm, catalog, player=""):
        for match in reversed(list(ARRIVAL.finditer(gm))):
            span = evidence_span(gm, match[0])
            if not span or not trusted(gm, match[0]) or not arrival_evidence(span[1]):
                continue
            room = location_phrase(match[1])
            if room:
                return self.location_label(room, catalog), match.start()
            if ENTRY_ORDER.search(match[0]):
                # The order of entry is not a place. Look for an immediately
                # narrated interior, distinct from an invitation to enter.
                for clause in sentences(gm[match.end():])[:2]:
                    description = INTERIOR_DESCRIPTION.match(clause)
                    if description and trusted(gm, clause):
                        room = location_phrase(description[0])
                        if room:
                            return self.location_label(room, catalog), gm.find(clause, match.end())
        # A narrated crossing can confirm an explicitly requested destination
        # without repeating the player's arrival verb.
        destination = travel_destination(player)
        if destination:
            for crossing in THRESHOLD.finditer(gm):
                start = max(gm.rfind(mark, 0, crossing.start()) for mark in ".!?;\n") + 1
                span = evidence_span(gm, crossing[0])
                if not span or not trusted(gm, crossing[0]) or not contains(span[1], place_key(destination)):
                    continue
                end = min((pos for mark in ".!?;" if (pos := gm.find(mark, crossing.end())) >= 0), default=len(gm))
                interior = INTERIOR.match(gm[end + 1:])
                if interior and trusted(gm, interior[0].strip()):
                    return self.location_label(destination, catalog), start
        return "", 0

    def location_label(self, value, catalog):
        value = clean_location_label(value)
        names = {row[1] for label in (place_name(value).casefold(), place_key(value))
                 for row in catalog.get(label, ()) if row[2] == "location"}
        return next(iter(names)) if len(names) == 1 else place_name(value)

    def interior_arrival(self, gm):
        """Resolve an actual crossing to the room named just before or after it."""
        for crossing in reversed(list(CROSSES_INSIDE.finditer(gm))):
            before = max(gm.rfind(mark, 0, crossing.start()) for mark in ".!?;\n") + 1
            clause = next(iter(sentences(gm[before:])), "")
            offset = gm.find(clause, before)
            if not clause or not trusted(gm, clause) or not arrival_evidence(clause):
                continue
            numbered = NUMBERED_ROOM.search(gm[before:crossing.start()])
            if numbered:
                return numbered[0], clause, offset
            following = next(iter(sentences(gm[offset + len(clause):])), "")
            interior = INTERIOR_DESCRIPTION.match(following)
            if interior and trusted(gm, following):
                end = gm.find(following, offset + len(clause)) + len(following)
                return location_phrase(interior[0]), gm[offset:end], offset
            for preceding in reversed(sentences(gm[max(0, before - 600):before])[-3:]):
                reveal = REVEALED_ROOM.search(preceding)
                if reveal and trusted(gm, preceding):
                    start = gm.rfind(preceding, max(0, before - 600), before)
                    return location_phrase(reveal[1]), gm[start:offset + len(clause)], offset
        return "", "", 0

    def update(self, player, gm, catalog, observations=(), signal=None, *, opening=False):
        """Interpret evidence into a single movement outcome, retaining intent separately."""
        intent = travel_destination(player)
        if OOC.fullmatch(player):
            return SceneUpdate()
        intent = self.location_label(intent, catalog)
        if signal and signal.get("movement_denied"):
            return SceneUpdate(intent, "blocked")
        if not movement_allowed(player, opening):
            return SceneUpdate(intent)
        anchor = re.split(r"['’]s\s+", place_key(intent))[-1] if intent else ""
        outcomes = []
        location, offset = self.arrival(gm, catalog, player)
        if location:
            proof = next(iter(sentences(gm[offset:])), "")
            outcomes.append((offset, "arrival", location, proof))
        room, proof, offset = self.interior_arrival(gm)
        if room:
            outcomes.append((offset, "arrival", self.location_label(room, catalog), proof))
        previous_anchor = False
        for clause in sentences(gm):
            offset = gm.find(clause)
            local_anchor = False
            if trusted(gm, clause):
                departure = PARTY_DEPARTURE.search(clause)
                if departure and not DIRECTIONS.search(clause) and not re.search(r"\b(?:before|until|unless|without)\s*$", clause[:departure.start()], re.I):
                    outcomes.append((offset, "departure", "", clause))
                elif not DIRECTIONS.search(clause) and ON_ROUTE.search(clause) and not BLOCKED_TRAVERSAL.search(clause):
                    outcomes.append((offset, "departure", "", clause))
                local_anchor = bool(anchor and contains(clause, anchor))
                if ((local_anchor or previous_anchor) and ARRIVED.search(clause) and arrival_evidence(clause)
                        and not PARTY_DEPARTURE.search(clause)
                        and not any(row[0] == offset and row[1] == "arrival" for row in outcomes)):
                    outcomes.append((offset, "arrival", intent, clause))
            span = evidence_span(gm, clause)
            if span and not span[2] and classify_span(span[1], False) == "observed" and BLOCKED_TRAVERSAL.search(clause):
                outcomes.append((offset, "blocked", "", clause))
                local_anchor = False
            previous_anchor = local_anchor
        for item in observations:
            proof = item["evidence"]
            if not trusted(gm, proof):
                continue
            kind, target = item["kind"], item["subject"]
            span = evidence_span(gm, proof)
            if kind == "arrival" and span and arrival_evidence(span[1]) and target and (
                contains(proof, place_key(target)) or (
                    intent and place_key(target) in {place_key(intent), anchor}
                    and any(contains(clause, anchor) and trusted(gm, clause) for clause in sentences(gm[:gm.find(proof)]))
                )
            ):
                target = intent if intent and place_key(target) == anchor else self.location_label(target, catalog)
                match = re.search(r"\s+".join(re.escape(word) for word in proof.split()), gm, re.I)
                if match and target:
                    outcomes.append((match.start(), kind, target, proof))
            elif kind == "departure" and PARTY_DEPARTURE.search(proof) and span and not DIRECTIONS.search(span[1]):
                match = re.search(r"\s+".join(re.escape(word) for word in proof.split()), gm, re.I)
                if match:
                    outcomes.append((match.start(), kind, "", proof))
        if signal and "movement" in signal:
            outcomes.append((signal["offset"], signal["movement"],
                             self.location_label(signal["destination"], catalog), signal["movement_evidence"]))
        if not outcomes:
            return SceneUpdate(intent)
        # An interruption cancels arrival cues earlier in the exchange. If
        # departure is known, the party stays in transit until a new arrival.
        offset, movement, destination, evidence = max(enumerate(outcomes),
            key=lambda item: (item[1][0], item[1][1] == "blocked", item[0]))[1]
        if movement == "blocked":
            departure = next((row for row in reversed(sorted(outcomes)) if row[1] == "departure"), None)
            if departure:
                return SceneUpdate(intent, "departure", "", departure[3], departure[0])
            return SceneUpdate(intent, "blocked", "", evidence, offset)
        return SceneUpdate(intent, movement, destination, evidence, offset)

    def save_update(self, db, turn, player, gm, catalog, observations=None):
        if observations is None:
            saved = db.execute("SELECT observations FROM campaign_scene_updates WHERE turn_id=?", (turn,)).fetchone()
            observations = json.loads(saved["observations"]) if saved else []
        stored = self.signal(db, turn) or {}
        signal = validate_scene(gm, stored)
        if stored.get("movement_denied"):
            signal["movement_denied"] = True
        opening = self.movement_context(db, turn)["opening"]
        update = self.update(player, gm, catalog, observations, signal, opening=opening)
        if update.movement == "arrival" and signal.get("movement") == "arrival" and update.offset > signal["offset"]:
            floor = signal["destination"]
            if FLOOR_LABEL.search(floor) and not FLOOR_LABEL.search(update.destination):
                room = clean_location_label(f"{update.destination} on {floor}") or update.destination
                update = SceneUpdate(update.intent, "arrival", self.location_label(room, catalog), update.evidence, update.offset)
        db.execute("""
            INSERT INTO campaign_scene_updates VALUES(?,?,?,?,?,?,?) ON CONFLICT(turn_id) DO UPDATE SET
                intent=excluded.intent,movement=excluded.movement,destination=excluded.destination,
                evidence=excluded.evidence,gm_offset=excluded.gm_offset,observations=excluded.observations
        """, (turn, update.intent, update.movement, update.destination, update.evidence, update.offset,
              json.dumps(observations, ensure_ascii=False)))
        return update, observations

    @staticmethod
    def signal(db, turn_id):
        row = db.execute("SELECT payload FROM campaign_scene_signals WHERE turn_id=?", (turn_id,)).fetchone()
        return json.loads(row["payload"]) if row else None

    @staticmethod
    def movement_context(db, turn_id):
        return db.execute("""
            SELECT current.player, NOT EXISTS (
                SELECT 1 FROM turns previous WHERE previous.campaign=current.campaign AND previous.id<current.id
            ) AS opening FROM turns current WHERE current.id=?
        """, (turn_id,)).fetchone()

    @staticmethod
    def save_signal(db, turn_id, gm, metadata, *, foreground=False):
        accepted = validate_scene(gm, metadata)
        recovered = corroborate_scene(gm, accepted) if foreground else {}
        signal = {**(SceneStore.signal(db, turn_id) or {}), **accepted, **recovered}
        proposed = metadata if isinstance(metadata, dict) else {}
        context = SceneStore.movement_context(db, turn_id)
        if proposed.get("_verified_movement_failure") is True or signal.get("movement_denied"):
            for key in ("movement", "destination", "movement_evidence", "offset"):
                signal.pop(key, None)
            signal["movement_denied"] = True
        permitted = movement_allowed(context["player"], context["opening"])
        if not permitted:
            for key in ("movement", "destination", "movement_evidence", "offset"):
                signal.pop(key, None)
        for field, unchanged in (("movement", "none"), ("conversation", "keep")):
            value = proposed.get(field)
            quote = proposed.get(f"{field}_evidence")
            failure = ("missing evidence" if not isinstance(quote, str) or not quote.strip()
                       else "evidence absent from narration" if exact_offset(gm, quote) is None
                       else "evidence did not support the proposed change")
            decision = ("rejected: verified movement failure" if field == "movement" and signal.get("movement_denied")
                        else "rejected: no player movement attempt" if field == "movement" and not permitted
                        and value not in (None, unchanged)
                        else "accepted" if field in accepted else "missing" if value is None
                        else "unchanged" if value == unchanged else f"rejected: {failure}")
            print("Scene validation:", json.dumps({
                "turn": turn_id, "field": field, "proposed": value, "decision": decision,
                "recovered": recovered.get(field), "signal": signal.get(field),
            }), flush=True)
        db.execute("INSERT OR REPLACE INTO campaign_scene_signals VALUES(?,?)",
                   (turn_id, json.dumps(signal, ensure_ascii=False)))
        return signal

    def project_focus(self, db, scene_id, turn_id, step):
        signal = self.signal(db, turn_id)
        if not signal or "conversation" not in signal:
            return
        db.execute("""
            INSERT INTO campaign_scene_focus VALUES(?,?,?,?,?)
            ON CONFLICT(scene_id) DO UPDATE SET turn_id=excluded.turn_id,step=excluded.step,
                speaker=excluded.speaker,evidence=excluded.evidence
            WHERE excluded.turn_id>=campaign_scene_focus.turn_id
        """, (scene_id, turn_id, step, signal["speaker"], signal["conversation_evidence"]))

    @staticmethod
    def transition(scene, update):
        if update.movement == "departure":
            return not scene["in_transit"]
        return update.movement == "arrival" and place_key(update.destination) != place_key(scene["location"])

    def active(self, db, campaign):
        return db.execute("SELECT * FROM campaign_scenes WHERE campaign=? AND ended_turn IS NULL", (campaign,)).fetchone()

    def start(self, db, campaign, turn_id, update, previous=None):
        if previous:
            db.execute("UPDATE campaign_scenes SET ended_turn=? WHERE id=?", (turn_id, previous["id"]))
        return db.execute("""
            INSERT INTO campaign_scenes(campaign,location,started_turn,last_turn,in_transit)
            VALUES(?,?,?,?,?) RETURNING *
        """, (campaign, update.destination, turn_id, turn_id, int(update.movement == "departure"))).fetchone()

    def record(self, db, campaign, turn_id, player, gm, metadata=None):
        if OOC.fullmatch(player):
            return
        if metadata is not None:
            self.save_signal(db, turn_id, gm, metadata, foreground=True)
        catalog = self.labels(db, campaign)
        scene = self.active(db, campaign)
        movement, _ = self.save_update(db, turn_id, player, gm, catalog)
        opening = movement
        previous = []
        if not scene and movement.movement not in {"arrival", "departure"}:
            previous = [row for row in db.execute("""
                SELECT id,player,gm FROM turns WHERE campaign=? AND id<?
                ORDER BY id DESC LIMIT 4
            """, (campaign, turn_id)) if not OOC.fullmatch(row["player"])]
            for index, row in enumerate(previous):
                prior, _ = self.save_update(db, row["id"], row["player"], row["gm"], catalog)
                if prior.movement in {"arrival", "departure"}:
                    opening = prior
                    previous = previous[:index + 1]
                    break
        if not scene or self.transition(scene, movement):
            scene = self.start(db, campaign, previous[-1]["id"] if previous else turn_id, opening, scene)
        for pos, entry in enumerate([*(tuple(row) for row in reversed(previous)), (turn_id, player, gm)], scene["step"] + 1):
            ident, action, narration = entry
            offset = 0
            if pos == 1:
                first, _ = self.save_update(db, ident, action, narration, catalog)
                if first.movement in {"arrival", "departure"}:
                    offset = first.offset
            db.execute("INSERT OR IGNORE INTO campaign_scene_turns VALUES(?,?,?,?)", (ident, scene["id"], pos, offset))
            self.actors(db, scene["id"], ident, pos, action, narration[offset:], catalog)
            if not conversation_ended(action):
                self.project_focus(db, scene["id"], ident, pos)
        db.execute("UPDATE campaign_scenes SET last_turn=?,step=? WHERE id=?", (turn_id, pos, scene["id"]))
        self.events(db, campaign, scene["id"], turn_id, gm)

    def actors(self, db, scene_id, turn_id, step, player, gm, catalog, observations=()):
        states = {}
        ending = conversation_ended(player)
        if ending:
            db.execute("""
                UPDATE campaign_scene_actors SET conversation_step=NULL,last_turn=?
                WHERE scene_id=? AND last_turn<=?
            """, (turn_id, scene_id, turn_id))
            db.execute("""
                UPDATE campaign_scene_focus SET speaker='',turn_id=?,step=?
                WHERE scene_id=? AND turn_id<=?
            """, (turn_id, step, scene_id, turn_id))
        for sentence in sentences(player):
            if not CONTACT.search(sentence) or RUMOUR.search(sentence) or ASSUMPTION.search(sentence) or PAST.search(sentence):
                continue
            for (entity, _, _), pos, _ in self.mentions(sentence, catalog, "npc"):
                if not THIRD_PARTY.search(sentence[:pos]) and not NEGATED.search(sentence[:pos]):
                    # Only extend a conversation with an NPC already present, or when GM confirms contact.
                    present = db.execute("""
                        SELECT present FROM campaign_scene_actors WHERE scene_id=? AND entity_id=?
                    """, (scene_id, entity)).fetchone()
                    if present and present["present"]:
                        states[entity] = (1, step if not ending and CONVERSATION.search(sentence) else None)
        speech = player_dialogue(player)
        continuation = speech and (not speech["target"] or REFERENCE.fullmatch(speech["target"]))
        pronoun_contact = (CONVERSATION.search(player) and re.search(r"\b(?:him|her|them)\b", player, re.I)
                           and not (RUMOUR.search(player) or ASSUMPTION.search(player) or PAST.search(player) or NEGATED.search(player)))
        if not ending and not states and (continuation or pronoun_contact):
            idle = setting_int("CIRCE_SCENE_CONVERSATION_TURNS", 6, 1, 50)
            conversation = db.execute("""
                SELECT entity_id FROM campaign_scene_actors WHERE scene_id=? AND present=1
                AND conversation_step>? AND last_turn<=? LIMIT 2
            """, (scene_id, step - idle, turn_id)).fetchall()
            if len(conversation) == 1:
                states[conversation[0]["entity_id"]] = (1, step)
            elif continuation and not conversation:
                # Unnamed, evidence-backed speakers may have a focus row before indexing identifies them.
                db.execute("""
                    UPDATE campaign_scene_focus SET turn_id=?,step=?
                    WHERE scene_id=? AND speaker<>'' AND step>? AND turn_id<=?
                """, (turn_id, step, scene_id, step - idle, turn_id))
        # Direct speech can mention absent NPCs and its punctuation can split
        # a sentence. Project roster changes from the surrounding narration.
        narration = DIALOGUE.sub(lambda match: ". " if match[0][1:-1].endswith((".", "!", "?")) else " ", gm)
        for sentence in sentences(narration):
            if RUMOUR.search(sentence) or ASSUMPTION.search(sentence) or PAST.search(sentence) or CONDITIONAL.search(sentence):
                continue
            for (entity, _, _), pos, end in self.mentions(sentence, catalog, "npc"):
                span = evidence_span(narration, sentence[:end])
                after = sentence[end:]
                if not span or span[2] or THIRD_PARTY.search(sentence[:pos]) or NEGATED.search(after):
                    continue
                if DEPARTS.match(after.lstrip(" ,")):
                    states[entity] = (0, None)
                elif PRESENT.match(after.lstrip(" ,")) or re.search(
                    r"\b(?:you (?:meet|greet|speak to|talk to|approach))\s*$", sentence[:pos], re.I
                ):
                    talking = not ending and (CONVERSATION.search(after) or states.get(entity, (0, None))[1])
                    states[entity] = (1, step if talking else None)
        for dialogue in DIALOGUE.finditer(gm):
            introduction = INTRODUCTION.match(dialogue[0])
            if not introduction or not INTRO_TAG.match(gm[dialogue.end():]):
                continue
            name = dialogue[0][introduction.end():].strip(" ,.!?\"”")
            for (entity, _, _), start, end in self.mentions(name, catalog, "npc"):
                if start or end != len(name) or not any(
                    candidate[0] == entity and CONTACT.search(player[:pos])
                    and not THIRD_PARTY.search(player[:pos]) and not NEGATED.search(player[:pos])
                    and not CONDITIONAL.search(player[:pos]) and not RUMOUR.search(player[:pos])
                    for candidate, pos, _ in self.mentions(player, catalog, "npc")
                ):
                    continue
                if states.get(entity) != (0, None):
                    states[entity] = (1, None if ending else step)
        for item in observations:
            proof = item["evidence"]
            if item["kind"] != "conversation" or not trusted(gm, proof) or not CONVERSATION.search(proof):
                continue
            subject = item["subject"]
            for (entity, _, _), start, end in self.mentions(subject, catalog, "npc"):
                if start or end != len(subject) or states.get(entity) == (0, None):
                    continue
                direct = False
                for (named, _, _), pos, stop in self.mentions(proof, catalog, "npc"):
                    if named != entity:
                        continue
                    speaking = CONVERSATION.search(proof[stop:])
                    direct = bool(re.search(r"\byou (?:speak|talk|turn) to\s*$", proof[:pos], re.I) or (
                        speaking and not self.mentions(proof[stop:stop + speaking.start()], catalog, "npc")
                    ))
                    if direct:
                        break
                if direct:
                    states[entity] = (1, None if ending else step)
        talking = [entity for entity, state in states.items() if state[1] == step]
        if talking:
            db.execute("""
                UPDATE campaign_scene_actors SET conversation_step=NULL
                WHERE scene_id=? AND last_turn<=? AND entity_id NOT IN (
            """ + ",".join("?" for _ in talking) + ")", (scene_id, turn_id, *talking))
        for entity, (present, conversation) in states.items():
            db.execute("""
                INSERT INTO campaign_scene_actors VALUES(?,?,?,?,?)
                ON CONFLICT(scene_id,entity_id) DO UPDATE SET
                    present=excluded.present,last_turn=excluded.last_turn,
                    conversation_step=CASE WHEN excluded.present=0 THEN NULL
                        ELSE coalesce(excluded.conversation_step,campaign_scene_actors.conversation_step) END
                WHERE excluded.last_turn>=campaign_scene_actors.last_turn
            """, (scene_id, entity, present, turn_id, conversation))
            if not present:
                db.execute("""
                    UPDATE campaign_scene_focus SET speaker='',turn_id=?,step=?
                    WHERE scene_id=? AND turn_id<=?
                    AND speaker=(SELECT name FROM entities WHERE id=?) COLLATE NOCASE
                """, (turn_id, step, scene_id, turn_id, entity))

    def events(self, db, campaign, scene_id, turn_id, gm):
        for proof in sentences(gm):
            if not trusted(gm, proof):
                continue
            opening = NEEDS.search(proof) or UNRESOLVED.search(proof)
            if opening:
                topic = topic_name(opening[1])
                if topic and not db.execute("""
                    SELECT 1 FROM campaign_open_events WHERE campaign=? AND topic=? COLLATE NOCASE
                    AND resolved_turn IS NULL
                """, (campaign, topic)).fetchone():
                    db.execute("""
                        INSERT INTO campaign_open_events(campaign,scene_id,topic,source_turn,evidence)
                        VALUES(?,?,?,?,?)
                    """, (campaign, scene_id, topic, turn_id, proof[:300]))
            elif RESOLVED.search(proof):
                for event in db.execute("""
                    SELECT id,topic FROM campaign_open_events WHERE campaign=? AND resolved_turn IS NULL
                """, (campaign,)).fetchall():
                    if contains(proof, event["topic"]):
                        db.execute("UPDATE campaign_open_events SET resolved_turn=?,resolution_evidence=? WHERE id=?",
                                   (turn_id, proof[:300], event["id"]))

    def reconcile(self, db, campaign, turn_id, *, startup=False, observations=None, repair=False):
        scene = self.active(db, campaign)
        if not scene:
            return
        if not (startup or repair) and scene["last_turn"] != turn_id:
            return
        # A late extractor can resolve a new NPC in this scene. It cannot revive a previous scene.
        member = db.execute("SELECT * FROM campaign_scene_turns WHERE turn_id=? AND scene_id=?", (turn_id, scene["id"])).fetchone()
        if not member or member["step"] < scene["step"] - 3:
            return
        catalog = self.labels(db, campaign)
        if scene["location"]:
            db.execute("UPDATE campaign_scenes SET location=? WHERE id=?", (self.location_label(scene["location"], catalog), scene["id"]))
        rows = db.execute("""
            SELECT t.id,t.player,t.gm,m.gm_offset,m.step
            FROM campaign_scene_turns m JOIN turns t ON t.id=m.turn_id
            WHERE m.scene_id=? AND m.step>=? ORDER BY m.step
        """, (scene["id"], max(1, scene["step"] - 3) if startup else member["step"])).fetchall()
        for index, row in enumerate(rows):
            update, cues = self.save_update(db, row["id"], row["player"], row["gm"], catalog,
                                            observations if row["id"] == turn_id else None)
            if self.transition(scene, update):
                old_id = scene["id"]
                if row["step"] == 1:
                    db.execute("UPDATE campaign_scenes SET location=?,in_transit=? WHERE id=?",
                               (update.destination, int(update.movement == "departure"), old_id))
                    db.execute("DELETE FROM campaign_scene_actors WHERE scene_id=?", (old_id,))
                    db.execute("DELETE FROM campaign_scene_focus WHERE scene_id=?", (old_id,))
                else:
                    scene = self.start(db, campaign, row["id"], update, scene)
                    db.execute("""
                        UPDATE campaign_scenes SET step=?,last_turn=(
                            SELECT max(turn_id) FROM campaign_scene_turns WHERE scene_id=? AND step<?
                        ) WHERE id=?
                    """, (row["step"] - 1, old_id, row["step"], old_id))
                    db.execute("UPDATE campaign_open_events SET scene_id=? WHERE scene_id=? AND source_turn>=?",
                               (scene["id"], old_id, row["id"]))
                for step, tail in enumerate(rows[index:], 1):
                    gm_offset = update.offset if step == 1 else 0
                    db.execute("UPDATE campaign_scene_turns SET scene_id=?,step=?,gm_offset=? WHERE turn_id=?",
                               (scene["id"], step, gm_offset, tail["id"]))
                    _, tail_cues = self.save_update(db, tail["id"], tail["player"], tail["gm"], catalog,
                                                    observations if tail["id"] == turn_id else None)
                    self.actors(db, scene["id"], tail["id"], step, tail["player"], tail["gm"][gm_offset:], catalog, tail_cues)
                    if not conversation_ended(tail["player"]):
                        self.project_focus(db, scene["id"], tail["id"], step)
                db.execute("UPDATE campaign_scenes SET step=?,last_turn=? WHERE id=?",
                           (len(rows) - index, rows[-1]["id"], scene["id"]))
                if len(rows) - index > 1:
                    self.reconcile(db, campaign, rows[-1]["id"], startup=True)
                return
            self.actors(db, scene["id"], row["id"], row["step"], row["player"], row["gm"][row["gm_offset"]:], catalog, cues)
            if not conversation_ended(row["player"]):
                self.project_focus(db, scene["id"], row["id"], row["step"])

    def snapshot(self, campaign):
        with self.connect() as db:
            db.execute("BEGIN")
            scene = self.active(db, campaign)
            if not scene:
                return None
            idle = setting_int("CIRCE_SCENE_CONVERSATION_TURNS", 6, 1, 50)
            actors = db.execute("""
                SELECT a.entity_id,e.name,a.conversation_step FROM campaign_scene_actors a
                JOIN entities e ON e.id=a.entity_id AND e.campaign=?
                WHERE a.scene_id=? AND a.present=1
                AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=a.entity_id)
                ORDER BY a.last_turn DESC,a.entity_id LIMIT 24
            """, (campaign, scene["id"])).fetchall()
            focus = db.execute("SELECT * FROM campaign_scene_focus WHERE scene_id=?", (scene["id"],)).fetchone()
            history = db.execute("""
                SELECT t.player,substr(t.gm,m.gm_offset+1) AS gm
                FROM campaign_scene_turns m JOIN turns t ON t.id=m.turn_id
                WHERE m.scene_id=? ORDER BY m.step DESC LIMIT 4
            """, (scene["id"],)).fetchall()
            current_events = db.execute("""
                SELECT id,scene_id,topic,source_turn FROM campaign_open_events
                WHERE campaign=? AND scene_id=? AND resolved_turn IS NULL
                ORDER BY source_turn DESC,id LIMIT 16
            """, (campaign, scene["id"])).fetchall()
            open_events = current_events + (db.execute("""
                SELECT id,scene_id,topic,source_turn FROM campaign_open_events
                WHERE campaign=? AND scene_id<>? AND resolved_turn IS NULL
                ORDER BY source_turn DESC,id LIMIT ?
            """, (campaign, scene["id"], 16 - len(current_events))).fetchall() if len(current_events) < 16 else [])
        participants = [row["name"] for row in actors if row["conversation_step"] is not None
                        and row["conversation_step"] > scene["step"] - idle]
        if focus and not any(row["conversation_step"] is not None and row["conversation_step"] > focus["step"]
                             for row in actors):
            participants = [focus["speaker"]] if focus["speaker"] and focus["step"] > scene["step"] - idle else []
        history = [{"player": row["player"][:1200], "gm": row["gm"][:1800]} for row in reversed(history)]
        return {
            "id": scene["id"], "location": scene["location"], "started_turn": scene["started_turn"],
            "in_transit": bool(scene["in_transit"]),
            "actor_ids": [row["entity_id"] for row in actors], "actors": [row["name"] for row in actors],
            "conversation": participants,
            "conversation_topic": conversation_topic(history, participants[0], (
                row["name"] for row in actors if row["name"] != participants[0])) if len(participants) == 1 else "",
            "history": history,
            "open_events": [dict(row) for row in open_events],
        }


def merge_actor(db, source, target):
    rows = db.execute("SELECT * FROM campaign_scene_actors WHERE entity_id=?", (source,)).fetchall()
    for row in rows:
        db.execute("""
            INSERT INTO campaign_scene_actors VALUES(?,?,?,?,?)
            ON CONFLICT(scene_id,entity_id) DO UPDATE SET present=excluded.present,last_turn=excluded.last_turn,
                conversation_step=excluded.conversation_step
            WHERE excluded.last_turn>campaign_scene_actors.last_turn
        """, (row["scene_id"], target, row["present"], row["last_turn"], row["conversation_step"]))
    db.execute("DELETE FROM campaign_scene_actors WHERE entity_id=?", (source,))
