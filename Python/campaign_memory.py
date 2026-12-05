# SPDX-License-Identifier: AGPL-3.0-only
"""Persistent, campaign-scoped memory and Obsidian export for Circe."""
import json
import os
import re
import sqlite3
import shutil
import threading
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from campaign_clock import SCHEMA as CLOCK_SCHEMA, annotate_history, stamp_turn
from campaign_scene import SceneStore, departure_intent, merge_actor, place_key, sentences, travel_destination
from memory_backup import daily_snapshots, retention, startup_backups
from scene_protocol import SPEECH, label_key, named_introduction, validate_scene
from inventory_history import InventoryHistory
from memory_evidence import (
    Evidence, SCHEMA as EVIDENCE_SCHEMA, NEGATED, PAST, classify_span, contains, evidence_span,
    interacted, save_conflict, save_evidence, validate_fact,
)
from memory_retrieval import EventSearch, LocalEmbeddings, budget, event_terms, fit, history_topics, size

CATEGORIES = {"npc": "Characters", "location": "Locations", "faction": "Factions",
              "quest": "Quests", "lore": "Lore", "event": "Session journal"}
MUTABLE = {"location", "current_location", "workplace", "status", "disposition", "relationship",
           "progress", "occupation", "profession", "allegiance", "mood", "clothing", "condition",
           "health", "health_status", "current_health", "injury", "injuries", "intention", "intentions",
           "current_intention", "current_intentions", "current_goal", "current_goals", "attitude",
           "activity", "current_activity", "reputation", "weather", "time_of_day", "lighting", "outfit", "armor"}
IDENTITY = {"hair", "hair_color", "eyes", "eye_color", "build", "appearance",
            "ancestry", "species", "heritage", "height", "face", "skin_color",
            "skin", "complexion", "fur_color", "scale_color", "feather_color",
            "markings", "distinguishing_features", "ears", "horns", "tail", "wings",
            "age", "gender", "physical_description", "personality", "background", "birthplace", "scars"}
VISUAL_PRIORITY = ("ancestry", "species", "heritage", "skin_color", "complexion",
                   "fur_color", "scale_color", "feather_color", "appearance",
                   "hair", "eyes", "build", "distinguishing_features",
                   "clothing", "location", "current_location")
KEY_ALIASES = {"race": "ancestry", "skin_colour": "skin_color", "skin_tone": "skin_color",
               "fur_colour": "fur_color", "scale_colour": "scale_color",
               "feather_colour": "feather_color", "hair_colour": "hair_color",
               "eye_colour": "eye_color", "profession": "occupation", "current_health": "health",
               "health_status": "health", "current_intention": "intentions", "intention": "intentions",
               "current_intentions": "intentions", "current_relationship": "relationship"}


def fact_scope(key, requested):
    normalized = KEY_ALIASES.get(key, key)
    if normalized in IDENTITY or normalized in {"name", "full_name", "pronouns", "identity"}:
        return "stable"
    return "current" if normalized in MUTABLE or requested == "current" else "stable"

def prioritized_facts(facts, count, length):
    priority = {key:i for i,key in enumerate(VISUAL_PRIORITY)}
    return {k:v[:length] for k,v in sorted(facts.items(),key=lambda item:priority.get(item[0],len(priority)))[:count]}
RELATION_TYPES = {"located_at", "works_at", "lives_at", "member_of", "owns", "knows", "friend_of", "family_of", "ally_of", "rival_of", "enemy_of", "related_to", "part_of", "quest_at", "serves", "reports_to"}
CURRENT_RELATIONS = {"located_at", "works_at", "lives_at", "member_of"}
RELATION_EVIDENCE = {
    "located_at": r"at|in|inside|arriv\w+|stand\w+|wait\w+",
    "works_at": r"works?|worked|employ\w+|on duty",
    "lives_at": r"lives?|resides?|home",
    "member_of": r"member|joined|belongs?",
    "owns": r"owns?|owned|belongs?",
    "knows": r"knows?|met|recogniz\w+",
    "friend_of": r"friend\w*", "family_of": r"family|parent|sister|brother|daughter|son|spouse",
    "ally_of": r"all(?:y|ies|ied)|aligned", "rival_of": r"rivals?|competes?",
    "enemy_of": r"enem(?:y|ies)|hostile", "related_to": r"related|relation",
    "part_of": r"part|contains?", "quest_at": r"quest|mission|assignment",
    "serves": r"serves?|served|service", "reports_to": r"reports?|reported|commands?",
}
STOP = set("the a and or to of in on i me my it is am are was were you your this that with at for what who how can do as from about just have would could describe again".split())
SEAFARING_TERMS = {"nautical", "maritime", "seafaring", "sailing", "sailor", "seaman", "deckhand", "boatswain"}


def words(value):
    return {w for w in re.findall(r"[^\W_]+", str(value).casefold()) if len(w) > 2 and w not in STOP}


def connection_language(kind, quote):
    return bool(re.search(r"\b(?:" + RELATION_EVIDENCE[kind] + r")\b", quote, re.I))


def label_pattern(label):
    return r"(?<!\w)" + re.escape(label) + r"(?!\w)"


def naming_evidence(name, alias, visible, prior):
    """Only join labels when the scene supplies a naming bridge."""
    visible = visible.replace("**", "").replace("__", "")
    where_named = evidence_span(visible, name)
    if not where_named or classify_span(where_named[1], where_named[2]) in {"rumour", "assumption"}:
        return False
    full, short = label_pattern(name), label_pattern(alias)
    if re.search(full + r"\s*[,]?\s*(?:also known as|goes by|is called)\s+" + short, visible, re.I):
        return True
    if re.search(short + r"\s*(?:[,]\s*)?(?:introduces (?:himself|herself|themself) as|"
                 r"(?:(?:his|her|their) )?full name is|whose name is|"
                 r"confirms (?:that )?(?:he|she|they) (?:is|are)|"
                 r"reveals (?:that )?(?:his|her|their) (?:real |full )?name is)\s+" + full, visible, re.I):
        return True
    if re.search(short + r"\s+and\s+" + full + r"\s+are the same person\b", visible, re.I) or re.search(
        short + r"\s*[,]?\s*is short for\s+" + full, visible, re.I
    ):
        return True
    if re.search(r'''["“‘']\s*''' + short + r'[.!]\s+' + full + r'''[.!]?\s*["”’']''', visible, re.I) and re.search(
        short, re.sub(full, "", prior, flags=re.I), re.I
    ):
        return True
    introduction = re.search(r"\b(?:(?:my|his|her|their|the) (?:full )?name is|you can call me|you may call me|i am|i['’]m)\s+"
                             + full, visible, re.I)
    if not introduction:
        return False
    before_intro = re.sub(full, "", visible[:introduction.start()], flags=re.I)
    inquiry = re.search(r"\b(?:your|his|her|their) (?:full )?name\b|\bwho (?:are you|is (?:he|she))\b",
                        prior.split("\n", 1)[0] + " " + before_intro, re.I)
    return bool(re.search(short, before_intro[-220:], re.I) or
                (inquiry and re.search(short, re.sub(full, "", prior, flags=re.I), re.I)))


def compatible_npc_facts(db, ids, incoming):
    """Explicitly conflicting identity facts veto automatic consolidation."""
    keys = {"ancestry", "heritage", "gender", "pronouns"}
    values = {key: set() for key in keys}
    for eid in ids:
        for row in db.execute("SELECT key,value FROM facts WHERE entity_id=?", (eid,)):
            if row["key"] in keys:
                values[row["key"]].add(row["value"].casefold())
    for fact in incoming:
        if isinstance(fact, dict) and fact.get("key") in keys:
            value = plain(fact.get("value")).casefold()
            if value:
                values[fact["key"]].add(value)
    return all(len(options) < 2 for options in values.values())


def safe_name(value):
    value = re.sub(r'[<>:"/\\|?*\[\]#^]', "_", str(value)).strip(" .")[:90].rstrip(" .")
    if not value or value.upper() in {"CON", "PRN", "AUX", "NUL", *("COM"+str(i) for i in range(1,10)), *("LPT"+str(i) for i in range(1,10))}:
        value = "_" + value
    return value


def plain(value, limit=600):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def verified_claims(result, narration):
    verified = []
    claims = result.get("claims") or []
    if isinstance(claims, list):
        for claim in claims[:3]:
            if not isinstance(claim, dict):
                continue
            speaker, quote = plain(claim.get("speaker"), 90), plain(claim.get("quote"), 400).strip(' "“”')
            if not speaker or len(quote) < 6:
                continue
            name = label_pattern(speaker)
            verb = (r"(?:says|said|claims?|claimed|reports?|reported|tells?|told|replies|replied|"
                    r"explains?|explained|recalls?|recalled|whispers?|whispered|murmurs?|murmured)")
            attribution = r"\s+(?:(?:then|quietly|softly|finally)\s+)?" + verb + r"\b"
            whole = re.match(name + attribution + r"(?:\s+(?:to you|you that|you|that))?\s*[:,]?\s*(.+)", quote, re.I)
            if whole and evidence_span(narration, quote):
                quote = whole[1].strip(' "“”')
            if len(quote) > 400:
                continue
            words = re.escape(quote)
            forward = name + attribution + r"(?:\s+(?:to you|you|that|you that))?\s*[:,]?\s*[\"“]?" + words
            quoted = r"[\"“]" + words + r"[,!?\.]?[\"”]\s*,?\s*"
            backward = quoted + "(?:" + name + attribution + "|" + verb + r"\s+" + name + ")"
            colon = name + r"\s*:\s*[\"“]?" + words
            if re.search(forward + "|" + backward + "|" + colon, narration, re.I):
                verified.append((speaker, quote))
    return list(dict.fromkeys(verified))



EVENT_LABELS = {"npc_claim": "NPC claim", "rumour": "Rumour", "assumption": "Assumption"}
EVENT_BOUNDARY = r"(?=(?:NPC claim[ :(]|Witnessed:|Rumour[ :(]|Assumption[ :(]|Earlier (?:observation|correction):))"


def public_event(result, gm, player, spoken_turn):
    """Keep the original source spans and derive the searchable public summary."""
    entries = []
    event = plain(result.get("event"), 340)
    confirmation = plain(result.get("event_evidence") or event, 260)
    span = evidence_span(gm, confirmation)
    if spoken_turn and event and span and classify_span(span[1], span[2]) == "observed" and (
        set(event_terms(span[0])).intersection(event_terms(event))
    ):
        entries.append(Evidence("event", "gm", span[0]))
    for speaker, quote in verified_claims(result, gm):
        span = evidence_span(gm, quote)
        if span:
            kind = classify_span(span[1], span[2])
            entries.append(Evidence(kind if kind in {"rumour", "assumption"} else "npc_claim", "gm", span[0], speaker))
    for field, kind in (("rumours", "rumour"), ("assumptions", "assumption")):
        items = result.get(field)
        if not isinstance(items, list):
            continue
        for item in items[:3]:
            if not isinstance(item, dict):
                continue
            sources = [("player", player), ("gm", gm)]
            for role, text in sources:
                span = evidence_span(text, item.get("quote"))
                if span and classify_span(span[1], span[2]) == kind:
                    entries.append(Evidence(kind, role, span[0]))
                    break
    entries = list(dict.fromkeys(entries))
    rendered = []
    for entry in entries:
        if entry.kind == "event":
            line = "Witnessed: " + entry.quote
        else:
            label = EVENT_LABELS[entry.kind] + (f" ({entry.speaker})" if entry.speaker else "")
            line = f'{label}: “{entry.quote}”'
        if len(" ".join([*rendered, line])) <= 600:
            rendered.append(line)
    return " ".join(rendered), entries


def render_recollection(public, topic=""):
    """Render a compact, extractive answer using retrieved public facts only."""
    lines = []
    overview = {"occupation", "background", "role", "affiliation", "ancestry", "current_location", "location"}
    terms = set(event_terms(topic))
    for entity in public["established_entities"][:3]:
        facts = sorted(entity["facts"].items(), key=lambda item: (
            -len(terms.intersection(event_terms(" ".join(item)))), item[0] not in overview
        ))
        if facts:
            details = [f"{key.replace('_', ' ')}: {value}" for key, value in facts[:4]]
            lines.append(f"- Campaign record for {entity['name']}: " + ". ".join(details))
    for event in public["recent_events"][:4]:
        for part in re.split(r" " + EVENT_BOUNDARY, event):
            if not re.match(EVENT_BOUNDARY, part):
                claimed = re.search(r"\b(?:claimed|said|reported|told)\b", part, re.I)
                part = ("Recorded report: " if claimed else "Recorded summary: ") + part
            lines.append("- " + part)
    return "\n".join(dict.fromkeys(lines))


def md(value):
    # Prevent extracted text from creating arbitrary Markdown links or HTML.
    return str(value).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]").replace("<", "&lt;").replace(">", "&gt;")


def generated(text):
    return text.startswith("<!-- Circe generated -->") or text.startswith("---\ncirce_generated: true\n")


def metadata(kind, aliases=()):
    return "---\ncirce_generated: true\ntags: [circe/" + kind + "]\naliases: " + json.dumps(list(aliases), ensure_ascii=False) + "\n---\n\n"


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        previous = path.read_text(encoding="utf-8")
        if not generated(previous) or previous == text:
            return False  # Preserve manual notes and unchanged generated files.
    temp = path.with_suffix(".circe-tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)
    return True


FACT_SCHEMA = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array", "items": {
                "type": "object", "properties": {
                    "name": {"type": "string"},
                    "category": {"type": "string", "enum": list(CATEGORIES)},
                    "importance": {"type": "string", "enum": ["significant", "background"]},
                    "relevance": {"type": "string", "enum": ["direct", "plot", "requested", "background"]},
                    "evidence": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                    "connections": {"type": "array", "items": {
                        "type": "object", "properties": {
                            "kind": {"type": "string", "enum": sorted(RELATION_TYPES)},
                            "name": {"type": "string"},
                            "category": {"type": "string", "enum": list(CATEGORIES)},
                            "evidence": {"type": "string"}
                        }, "required": ["kind", "name", "category", "evidence"]
                    }},
                    "facts": {"type": "array", "items": {
                        "type": "object", "properties": {
                            "key": {"type": "string"}, "value": {"type": "string"},
                            "scope": {"type": "string", "enum": ["stable", "current"]},
                            "kind": {"type": "string", "enum": ["observed", "npc_claim", "rumour", "assumption"]},
                            "evidence": {"type": "string"}
                        }, "required": ["key", "value", "scope", "kind", "evidence"]
                    }}
                }, "required": ["name", "category", "importance", "relevance", "evidence", "aliases", "connections", "facts"]
            }
        },
        "event": {"type": "string"},
        "event_evidence": {"type": "string"},
        "claims": {"type": "array", "items": {"type": "object", "properties": {
            "speaker": {"type": "string"}, "quote": {"type": "string"}
        }, "required": ["speaker", "quote"]}},
        "rumours": {"type": "array", "items": {"type": "object", "properties": {
            "quote": {"type": "string"}
        }, "required": ["quote"]}},
        "assumptions": {"type": "array", "items": {"type": "object", "properties": {
            "quote": {"type": "string"}
        }, "required": ["quote"]}},
        "private_hook": {"type": "string"},
        "scene_updates": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["arrival", "departure", "conversation"]},
            "subject": {"type": "string"}, "evidence": {"type": "string"}
        }, "required": ["kind", "subject", "evidence"]}}
    },
    "required": ["entities", "event", "private_hook"]
}

EXTRACT_PROMPT = """
You are a campaign archivist, not a narrator. Return structured JSON only.
Extract only facts actually established by the visible player action and
visible GM reply. Never invent facts, infer unconfirmed anatomy or background,
or record hypothetical events as real. Never record a player's attempted
action as successful unless the GM confirmed it. OOC descriptions of existing
people or places may establish facts, but hypothetical questions do not.
Do not record a request to change narration style as a world fact.
Use canonical names from known_entities. If the player learns a previously
unnamed NPC's name, and the visible exchange or recent history confirms
identity, use the real name and include the old name(s) in aliases.
Never merge people just because they share an occupation, description,
or location. An alias must be based on evidence, not speculation.
Limit extraction to the most important 4 entities per exchange; keep fact values concise.
Create a NEW NPC record ONLY when that NPC and the player or party directly
interact in the current exchange, including a concrete quest interaction.
An OOC question, a rumour, or an NPC discussed by someone else is not contact.
Being named, visible, described, mentioned, or part of a crowd is NOT sufficient.
Never index the narrator Circe or the player's own character Morgana as an NPC.
For each NPC set relevance to direct, plot, requested, or background.
For direct/plot/requested, evidence must be a SHORT EXACT quotation of the latest
player message or latest GM narration proving that relevance (not earlier context).
Mark bystanders, generic enemies, nameless patrons and scenery as background.
If someone introduces their name in direct dialogue, include the prior established
label as an alias when the preceding scene confirms it (e.g. Girl becomes Lyra).
Do not create separate location records for ordinary unnamed rooms unless
significant. For known entities, refer to the existing canonical record.
Include direct connections only when established. Supply a verbatim evidence
span that names both endpoints and proves the relationship: works_at, located_at,
friend_of, enemy_of, member_of, part_of, etc. Connect named NPCs to named
locations when their role or presence is established.
Set scope stable for identity, ancestry, appearance, background or lore.
Set scope current for location, employment, health, relationships, current
intentions, clothing, mood, progress or status. Past employment is background.
For each fact give a short literal value copied from the exchange, its kind
(observed, npc_claim, rumour, assumption), and an exact evidence span naming
the subject and containing the value. Do not mix other speakers' facts.
If the source gives a different value for a known fact, include the differing
value and verbatim evidence. The database decides whether the value changes.
For NPCs prioritize explicit ancestry (use key ancestry), heritage when known,
skin_color/complexion, fur_color, scale_color or feather_color as appropriate,
hair, eyes, build, distinctive anatomy/markings, and current clothing/location.
Other keys include appearance, personality, occupation, disposition, relationship.
Never guess ancestry or skin colour; preserve those already established.
For named locations prioritize region, architecture, terrain, environment and
established culture, and current weather/time when actually stated.
Prefer precise atomic properties over a generic appearance paragraph.
Do not record speculative interpretations as facts.
The event is a short factual summary of events that REALLY occurred;
leave it empty for OOC questions/descriptions that did not advance the world.
Use event_evidence for a short exact span of GM narration that confirms the
event. Leave it empty if none exists. Put uncorroborated NPC statements in
claims as speaker plus an exact quote or exact reported phrase from the GM
reply. Do not copy claims into the confirmed event. Put rumours and assumptions
in their own arrays of exact quote spans from player or GM. State neither as
established. Event evidence must come from the GM narration.
Prefer concrete outcomes and discoveries over repeated greetings or conversation.
If appropriate, private_hook may be a SHORT possible future story direction,
not an established fact; otherwise leave it empty.
For an explicit (correct ...) or (retcon ...) use the player's exact wording
about the named entity and property. A recollection is not a correction.
"""


class CampaignMemory:
    def __init__(self, base=None, player_vault=None, gm_vault=None, *, embedder=None):
        self.base = Path(base or Path(__file__).parent)
        self.base.mkdir(parents=True, exist_ok=True)
        self.db = self.base / "circe-campaign.sqlite3"
        vault = Path(os.environ.get("CIRCE_OBSIDIAN_VAULT", Path.home() / "Desktop" / "Circe"))
        self.player = Path(player_vault or os.environ.get("CIRCE_PLAYER_VAULT", "").strip() or vault / "Player")
        self.gm = Path(gm_vault or os.environ.get("CIRCE_GM_VAULT", "").strip() or vault / "GM")
        self.link_prefix = self.player.name + "/" if self.player.parent.resolve() == self.gm.parent.resolve() else ""
        p, g = self.player.resolve(), self.gm.resolve()
        if p == g or p in g.parents or g in p.parents:
            raise ValueError("Player and GM sections must be separate, non-nested folders.")
        self.player.mkdir(parents=True, exist_ok=True)
        for folder in ("Characters", "Factions", "Hyperlinked campaign index", "Locations", "Lore", "Quests", "Session journal"):
            (self.player / folder).mkdir(parents=True, exist_ok=True)
        for folder in ("Future plot ideas", "GM plans", "Hidden lore", "Secrets"):
            (self.gm / folder).mkdir(parents=True, exist_ok=True)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="circe-memory")
        self.pending_lock = threading.Lock()
        self.queued_turns = set()
        self.lock = threading.RLock()
        if self.db.exists():
            startup_backups(self.db, self.base / "backups")
        self._projection = {}
        self.last_route = {}
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS turns(
                    id INTEGER PRIMARY KEY, campaign TEXT NOT NULL,
                    player TEXT NOT NULL, gm TEXT NOT NULL,
                    event TEXT DEFAULT '', private_hook TEXT DEFAULT '',
                    processed INTEGER NOT NULL DEFAULT 0,
                    created TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS entities(
                    id INTEGER PRIMARY KEY, campaign TEXT NOT NULL, category TEXT NOT NULL,
                    name TEXT NOT NULL COLLATE NOCASE, updated INTEGER NOT NULL,
                    first_encounter INTEGER,
                    UNIQUE(campaign, category, name));
                CREATE TABLE IF NOT EXISTS portrait_assets(
                    campaign TEXT NOT NULL, subject TEXT NOT NULL, route TEXT, attempted INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(campaign, subject));
                CREATE TABLE IF NOT EXISTS portrait_profiles(
                    campaign TEXT NOT NULL, subject TEXT NOT NULL,
                    facts TEXT NOT NULL DEFAULT '{}', appearance TEXT NOT NULL DEFAULT '{}',
                    settings TEXT NOT NULL DEFAULT '{}', locked INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(campaign,subject));
                CREATE TABLE IF NOT EXISTS artwork_models(
                    campaign TEXT NOT NULL, subject TEXT NOT NULL, settings TEXT NOT NULL,
                    PRIMARY KEY(campaign,subject));
                CREATE TABLE IF NOT EXISTS portrait_versions(
                    campaign TEXT NOT NULL, subject TEXT NOT NULL, route TEXT NOT NULL,
                    seed INTEGER, prompt TEXT NOT NULL DEFAULT '', negative TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, generation TEXT,
                    PRIMARY KEY(campaign,subject,route));
                CREATE TABLE IF NOT EXISTS entity_id_sequence(id INTEGER PRIMARY KEY CHECK(id=1), last_id INTEGER NOT NULL);
                INSERT OR IGNORE INTO entity_id_sequence SELECT 1,COALESCE(max(id),0) FROM entities;
                CREATE TABLE IF NOT EXISTS facts(
                    entity_id INTEGER NOT NULL REFERENCES entities(id),
                    key TEXT NOT NULL, value TEXT NOT NULL, turn_id INTEGER NOT NULL,
                    PRIMARY KEY(entity_id, key));
                CREATE TABLE IF NOT EXISTS aliases(
                    entity_id INTEGER NOT NULL, alias TEXT NOT NULL COLLATE NOCASE,
                    PRIMARY KEY(entity_id, alias));
                CREATE TABLE IF NOT EXISTS connections(
                    source INTEGER NOT NULL, target INTEGER NOT NULL,
                    kind TEXT NOT NULL, turn_id INTEGER NOT NULL,
                    PRIMARY KEY(source,target,kind));
                CREATE TABLE IF NOT EXISTS merged_records(
                    campaign TEXT NOT NULL, category TEXT NOT NULL, old_name TEXT NOT NULL,
                    canonical_id INTEGER NOT NULL, snapshot TEXT NOT NULL,
                    PRIMARY KEY(campaign,category,old_name));
                CREATE TABLE IF NOT EXISTS hidden_entities(
                    entity_id INTEGER PRIMARY KEY REFERENCES entities(id),
                    hidden_at TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE INDEX IF NOT EXISTS turns_campaign ON turns(campaign, id);
                CREATE INDEX IF NOT EXISTS entities_campaign_updated ON entities(campaign, updated);
                CREATE INDEX IF NOT EXISTS aliases_label ON aliases(alias);
                CREATE INDEX IF NOT EXISTS connections_target ON connections(target);
                CREATE INDEX IF NOT EXISTS turns_campaign_processed ON turns(campaign, processed, id);
                CREATE INDEX IF NOT EXISTS turns_private_hooks ON turns(campaign,id) WHERE private_hook!='';
            """)
            columns = {r["name"] for r in db.execute("PRAGMA table_info(facts)")}
            if "generation" not in {r["name"] for r in db.execute("PRAGMA table_info(portrait_versions)")}:
                db.execute("ALTER TABLE portrait_versions ADD COLUMN generation TEXT")
            if "scope" not in columns:
                db.execute("ALTER TABLE facts ADD COLUMN scope TEXT NOT NULL DEFAULT 'stable'")
                db.executemany("UPDATE facts SET scope='current' WHERE key=?", [(k,) for k in MUTABLE])
            if "first_encounter" not in {r["name"] for r in db.execute("PRAGMA table_info(entities)")}:
                # Pre-existing NPCs have already been established in the campaign.
                db.execute("ALTER TABLE entities ADD COLUMN first_encounter INTEGER")
                db.execute("UPDATE entities SET first_encounter=0 WHERE category='npc'")
            db.execute("CREATE INDEX IF NOT EXISTS entities_first_encounter ON entities(campaign, first_encounter)")
            # Upgrade any older exact NPC-location facts into direct graph links.
            db.execute("""
                INSERT OR IGNORE INTO connections(source,target,kind,turn_id)
                SELECT e.id,l.id,CASE WHEN f.key='workplace' THEN 'works_at' ELSE 'located_at' END,f.turn_id
                FROM facts f JOIN entities e ON f.entity_id=e.id
                JOIN entities l ON l.campaign=e.campaign AND l.category='location'
                    AND l.name=f.value COLLATE NOCASE
                WHERE e.category='npc' AND f.key IN ('location','current_location','workplace')
                  AND NOT EXISTS(SELECT 1 FROM connections c WHERE c.source=e.id AND
                    c.kind=CASE WHEN f.key='workplace' THEN 'works_at' ELSE 'located_at' END)
            """)

            db.executescript(EVIDENCE_SCHEMA)
            db.executescript(CLOCK_SCHEMA)

        model = os.environ.get("CIRCE_EMBED_MODEL", "").strip()
        from pf2e_retries import CheckHistory
        from campaign_gameplay import CampaignGameplay
        from campaign_corrections import CampaignCorrections
        self.check_history = CheckHistory(self.connect)
        self.gameplay = CampaignGameplay(self.connect)
        self.scenes = SceneStore(self.connect)
        self.corrections = CampaignCorrections(self)
        self.event_search = EventSearch(self.connect, embedder or (LocalEmbeddings(model) if model else None),
                                        self.base / "semantic-index")
        self.inventory_history = InventoryHistory(self)
        from encounter_resolution import EncounterHistory
        self.encounters = EncounterHistory(self.connect)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def recent(self, campaign, fallback=None):
        with self.connect() as db:
            rows = db.execute("""
                SELECT player,gm FROM turns WHERE campaign=? AND gm<>'' AND ltrim(player) NOT LIKE '(%'
                ORDER BY id DESC LIMIT 4
            """, (campaign,)).fetchall()
            has_corrections = not rows and db.execute(
                "SELECT 1 FROM campaign_corrections WHERE campaign=? LIMIT 1", (campaign,)).fetchone()
        if not rows and not has_corrections:
            return [{"player":str(t.get("player",""))[:1200],"gm":str(t.get("gm",""))[:1800]} for t in (fallback or [])[-4:] if isinstance(t,dict)]
        return [{"player": r["player"][:1200], "gm": r["gm"][:1800]} for r in reversed(rows)]

    def entities(self, campaign, ids=None):
        if ids is not None and not ids:
            return []
        filter_sql = "" if ids is None else " AND e.id IN (" + ",".join("?" for _ in ids) + ")"
        args = (campaign,) if ids is None else (campaign,*ids)
        with self.connect() as db:
            rows = db.execute("""
                SELECT e.id,e.name,e.category,e.updated,f.key,f.value,f.scope
                FROM entities e LEFT JOIN facts f ON f.entity_id=e.id
                WHERE e.campaign=? AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
                """ + filter_sql + " ORDER BY e.updated DESC, f.key", args).fetchall()
            alias_rows = db.execute("SELECT a.entity_id,a.alias FROM aliases a JOIN entities e ON e.id=a.entity_id WHERE e.campaign=?" + filter_sql, args).fetchall()
            links = db.execute("""
                SELECT c.source,c.target,c.kind,s.name AS source_name,s.category AS source_category,
                t.name AS target_name,t.category AS target_category
                FROM connections c JOIN entities s ON s.id=c.source JOIN entities t ON t.id=c.target
                WHERE s.campaign=? AND t.campaign=?
                AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=s.id OR h.entity_id=t.id)
            """ + ("" if ids is None else " AND (s.id IN (" + ",".join("?" for _ in ids) + ") OR t.id IN (" + ",".join("?" for _ in ids) + "))"),
                (campaign,campaign) if ids is None else (campaign,campaign,*ids,*ids)).fetchall()
        entities = {}
        for row in rows:
            entity = entities.setdefault(row["id"], {"id": row["id"], "name": row["name"], "category": row["category"], "facts": {}, "current": {}, "aliases": [], "connections": []})
            if row["key"]:
                entity["facts"][row["key"]] = row["value"]
                if fact_scope(row["key"], row["scope"]) == "current":
                    entity["current"][row["key"]] = row["value"]
        for row in alias_rows:
            if row["entity_id"] in entities:
                entities[row["entity_id"]]["aliases"].append(row["alias"])
        for row in links:
            if row["source"] in entities:
                entities[row["source"]]["connections"].append({"name": row["target_name"], "category": row["target_category"], "kind": row["kind"]})
            if row["target"] in entities:
                entities[row["target"]]["connections"].append({"name": row["source_name"], "category": row["source_category"], "kind": row["kind"], "incoming": True})
        return list(entities.values())

    def find_entity(self, db, campaign, category, name, include_alias=False):
        row = db.execute("SELECT * FROM entities WHERE campaign=? AND category=? AND name=? COLLATE NOCASE", (campaign,category,name)).fetchone()
        if row or not include_alias:
            return row
        matches = db.execute("SELECT DISTINCT e.* FROM entities e JOIN aliases a ON a.entity_id=e.id WHERE e.campaign=? AND e.category=? AND a.alias=? COLLATE NOCASE", (campaign,category,name)).fetchall()
        return matches[0] if len(matches) == 1 else None

    def permit_procedure(self, campaign, npc_name, scene):
        """Ground a local procedure once. An unresolved player action is never its source."""
        scene = scene or {}
        location = scene.get("location") or ""
        key = "permit_procedure"
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            npc = self.find_entity(db, campaign, "npc", npc_name, include_alias=True)
            place = self.find_entity(db, campaign, "location", location, include_alias=True) if location else None
            subjects = [row for row in (place, npc) if row is not None and not db.execute(
                "SELECT 1 FROM hidden_entities WHERE entity_id=?", (row["id"],)).fetchone()]
            ids = [row["id"] for row in subjects]
            facts = [fact for eid in ids for fact in db.execute(
                "SELECT key,value FROM facts WHERE entity_id=? ORDER BY key", (eid,))]
            established = list(dict.fromkeys(fact["value"] for fact in facts if
                fact["key"] in {key, "permit_policy", "permit_requirement", "permit_issuer", "permit_cost",
                                "permit_office", "entry_policy", "entry_requirements", "passage_rules"}
                or (re.search(r"\b(?:permits?|papers|passage)\b", fact["value"], re.I)
                    and fact["key"] in {"duties","rules","restrictions","procedure","description"})))
            for turn in scene.get("history", [])[-4:]:
                for clause in sentences(SPEECH.sub("", turn.get("gm", ""))):
                    if re.search(r"\bpermits?\b", clause, re.I) and re.search(
                        r"\b(?:issu\w*|requir\w*|cannot|must|desk|clerk|office|authoriz\w*|without|only)\b", clause, re.I
                    ) and not re.search(r"\b(?:if|maybe|might|rumou?r|apparently|supposedly)\b", clause, re.I):
                        established.append(clause.strip())
            if established:
                return list(dict.fromkeys(established))
            history = " ".join(turn.get("gm", "") for turn in scene.get("history", [])[-4:])
            if not place and (not npc or (npc["id"] not in scene.get("actor_ids", [])
                                         and not contains(history, npc["name"]))):
                return []
            if not subjects or not re.search(
                r"\b(?:guard|sentry|checkpoint|gate|customs)\b",
                location + " " + " ".join(fact["value"] for fact in facts), re.I
            ):
                return []
            # Fill the procedural gap without setting a fee, inventing a named NPC,
            # adjudicating an exception, or changing the party's scene.
            site = f"At {location}, the" if location else "The"
            value = f"{site} duty clerk handles permit applications. The guard checks permits for passage."
            if any(pattern.search(value) for pattern in self.corrections.retired_passages(campaign)):
                return []
            turn = db.execute("INSERT INTO turns(campaign,player,gm,processed) VALUES(?,?,?,1)",
                              (campaign, "(GM establishes permit procedure)", value)).lastrowid
            eid = subjects[0]["id"]
            db.execute("INSERT INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,'stable')",
                       (eid, key, value, turn))
            save_evidence(db, campaign, turn, Evidence("observed", "gm", value),
                          entity=eid, key=key, value=value, accepted=True)
        self.worker.submit(self.export, campaign)
        return [value]

    def full_npc_name(self, db, campaign, name, gm, scene):
        """Recover an explicitly observed full form even if extraction kept the short label."""
        if len(name.split()) != 1:
            return name
        pattern = r"(?i:" + label_pattern(name) + r")\s+[A-Z][\w'’\-]*(?:\s+[A-Z][\w'’\-]*){0,2}"
        candidates = [m.group() for m in re.finditer(pattern, gm.replace("**", "").replace("__", ""))]
        candidates.extend(row["name"] for row in db.execute("""
            SELECT name FROM entities WHERE campaign=? AND category='npc'
            AND substr(name,1,length(?)+1)=(? || ' ') COLLATE NOCASE
        """, (campaign, name, name)))
        proven = {value.casefold(): value for value in candidates if naming_evidence(value, name, gm, scene)}
        if len(proven) != 1:
            return name
        full = next(iter(proven.values()))
        return full if name in self.npc_aliases(db, campaign, full, [name], [], gm, scene) else name

    def npc_aliases(self, db, campaign, name, proposed, facts, visible, prior):
        candidates = [plain(label, 90) for label in proposed if isinstance(label, str)]
        if len(name.split()) > 1:
            candidates.append(name.split()[0])
        for alias in dict.fromkeys(candidates):
            if not alias or alias.casefold() == name.casefold() or not naming_evidence(name, alias, visible, prior):
                continue
            labels = db.execute("""
                SELECT DISTINCT e.id,e.name,h.entity_id AS hidden FROM entities e
                LEFT JOIN aliases a ON a.entity_id=e.id LEFT JOIN hidden_entities h ON h.entity_id=e.id
                WHERE e.campaign=? AND e.category='npc'
                AND (e.name=? COLLATE NOCASE OR a.alias=? COLLATE NOCASE
                OR substr(e.name,1,length(?)+1)=(? || ' ') COLLATE NOCASE)
            """, (campaign, alias, alias, alias, alias)).fetchall()
            if any(row["hidden"] or row["name"].casefold() not in {alias.casefold(), name.casefold()}
                   for row in labels):
                continue
            canonical = self.find_entity(db, campaign, "npc", name)
            ids = {row["id"] for row in labels}
            if canonical:
                ids.add(canonical["id"])
            if compatible_npc_facts(db, ids, facts):
                yield alias

    def merge(self, db, campaign, category, old, canonical):
        """Merge an evidence-backed duplicate, retaining all original data in an audit snapshot."""
        if old["id"] == canonical["id"]:
            return
        source, target = old["id"], canonical["id"]
        merge_actor(db, source, target)
        db.execute("UPDATE entity_id_sequence SET last_id=max(last_id,?) WHERE id=1", (source,))
        if category == "npc":
            db.execute("""
                INSERT OR IGNORE INTO artwork_models(campaign,subject,settings)
                SELECT campaign,?,settings FROM artwork_models WHERE campaign=? AND subject=?
            """, (f"npc-{target}", campaign, f"npc-{source}"))
            db.execute("""
                INSERT OR IGNORE INTO portrait_profiles(campaign,subject,facts,appearance,settings,locked)
                SELECT campaign,?,facts,appearance,settings,locked FROM portrait_profiles WHERE campaign=? AND subject=?
            """, (f"npc-{target}", campaign, f"npc-{source}"))
            db.execute("""
                INSERT OR IGNORE INTO portrait_versions(campaign,subject,route,seed,prompt,negative,created,generation)
                SELECT campaign,?,route,seed,prompt,negative,created,generation FROM portrait_versions WHERE campaign=? AND subject=?
            """, (f"npc-{target}", campaign, f"npc-{source}"))
            db.execute("""
                INSERT INTO portrait_assets(campaign,subject,route,attempted)
                SELECT campaign,?,route,attempted FROM portrait_assets WHERE campaign=? AND subject=?
                ON CONFLICT(campaign,subject) DO UPDATE SET
                    route=COALESCE(portrait_assets.route, excluded.route),
                    attempted=max(portrait_assets.attempted, excluded.attempted)
            """, (f"npc-{target}", campaign, f"npc-{source}"))
            db.execute("DELETE FROM portrait_assets WHERE campaign=? AND subject=?", (campaign, f"npc-{source}"))
            encounter = min((value for value in (old["first_encounter"], canonical["first_encounter"]) if value is not None), default=None)
            db.execute("UPDATE entities SET first_encounter=? WHERE id=?", (encounter, target))
        old_facts = db.execute("SELECT * FROM facts WHERE entity_id=?", (source,)).fetchall()
        old_links = db.execute("SELECT * FROM connections WHERE source=? OR target=?", (source,source)).fetchall()
        old_aliases = db.execute("SELECT alias FROM aliases WHERE entity_id=?", (source,)).fetchall()
        db.execute("INSERT OR IGNORE INTO merged_records VALUES(?,?,?,?,?)", (campaign,category,old["name"],target,json.dumps({"entity":dict(old),"facts":[dict(x) for x in old_facts],"connections":[dict(x) for x in old_links],"aliases":[x["alias"] for x in old_aliases]})))
        for fact in old_facts:
            existing = db.execute("SELECT * FROM facts WHERE entity_id=? AND key=?", (target,fact["key"])).fetchone()
            scope = fact_scope(fact["key"], existing["scope"] if existing else fact["scope"])
            if existing and scope == "stable" and fact["value"].casefold() != existing["value"].casefold():
                incoming = db.execute("""
                    SELECT id FROM memory_evidence WHERE campaign=? AND entity_id=? AND property=?
                    AND turn_id=? AND accepted=1 ORDER BY id DESC LIMIT 1
                """, (campaign, source, fact["key"], fact["turn_id"])).fetchone()
                evidence_id = incoming["id"] if incoming else save_evidence(
                    db, campaign, fact["turn_id"], Evidence("legacy", "legacy", ""),
                    entity=source, key=fact["key"], value=fact["value"], accepted=True,
                )
                save_conflict(db, campaign, target, fact["key"], existing, evidence_id, "merge conflict")
            elif not existing or (scope == "current" and fact["turn_id"] > existing["turn_id"]):
                db.execute("INSERT OR REPLACE INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)",
                           (target,fact["key"],fact["value"],fact["turn_id"],scope))
        db.execute("UPDATE memory_evidence SET entity_id=? WHERE campaign=? AND entity_id=?", (target, campaign, source))
        db.execute("UPDATE OR IGNORE memory_conflicts SET entity_id=? WHERE campaign=? AND entity_id=?", (target, campaign, source))
        for alias in [old["name"]] + [x["alias"] for x in old_aliases]:
            if alias.casefold() != canonical["name"].casefold():
                db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (target,alias))
        db.execute("DELETE FROM connections WHERE source=? OR target=?", (source,source))
        for link in old_links:
            a = target if link["source"] == source else link["source"]
            b = target if link["target"] == source else link["target"]
            if a != b:
                db.execute("INSERT OR IGNORE INTO connections VALUES(?,?,?,?)", (a,b,link["kind"],link["turn_id"]))
        db.execute("UPDATE merged_records SET canonical_id=? WHERE canonical_id=?", (target,source))
        db.execute("""
            INSERT OR IGNORE INTO npc_attitudes(campaign,actor,npc,inclination)
            SELECT campaign,actor,?,inclination FROM npc_attitudes WHERE campaign=? AND npc=?
        """, (target, campaign, source))
        db.execute("DELETE FROM npc_attitudes WHERE campaign=? AND npc=?", (campaign, source))
        db.execute("DELETE FROM aliases WHERE entity_id=?", (source,))
        db.execute("DELETE FROM facts WHERE entity_id=?", (source,))
        db.execute("DELETE FROM hidden_entities WHERE entity_id=?", (source,))
        db.execute("DELETE FROM entities WHERE id=?", (source,))

    def rename_entity(self, db, campaign, old, name):
        db.execute("INSERT OR IGNORE INTO merged_records VALUES(?,?,?,?,?)",
                   (campaign, old["category"], old["name"], old["id"], json.dumps({"entity": dict(old)})))
        db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (old["id"], old["name"]))
        db.execute("UPDATE entities SET name=? WHERE id=?", (name, old["id"]))
        return self.find_entity(db, campaign, old["category"], name)

    def archive_alias_notes(self, campaign, active_names):
        """Move only obsolete auto-generated alias notes out of the vault, never manual notes."""
        with self.connect() as db:
            old = db.execute("SELECT category,old_name FROM merged_records WHERE campaign=?", (campaign,)).fetchall()
        for row in old:
            category, name = row["category"], row["old_name"]
            if (category, name.casefold()) in active_names:
                continue
            path = self.player / CATEGORIES[category] / safe_name(campaign) / (safe_name(name) + ".md")
            if path.is_file() and generated(path.read_text(encoding="utf-8")):
                destination = self.base / "archived-notes" / safe_name(campaign) / CATEGORIES[category] / path.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    n = 2
                    while destination.with_name(destination.stem + f"-{n}.md").exists():
                        n += 1
                    destination = destination.with_name(destination.stem + f"-{n}.md")
                shutil.move(str(path), str(destination))

    def entity_labels(self, campaign):
        """Read a lightweight, campaign-scoped snapshot of normalized names and aliases."""
        with self.connect() as db:
            rows = db.execute("""
              SELECT e.id,e.name AS label,e.updated,e.category FROM entities e
              WHERE e.campaign=? AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
              UNION ALL
              SELECT e.id,a.alias,e.updated,e.category FROM aliases a JOIN entities e ON e.id=a.entity_id
              WHERE e.campaign=? AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
            """,(campaign,campaign)).fetchall()
        return [(row["id"], re.sub(r"[^\w]+"," ",row["label"].casefold()).strip(), row["updated"], row["category"])
                for row in rows]

    def matching_ids(self, campaign, text, limit=8, category=None, *, labels=None):
        """Match complete names/aliases, not arbitrary words inside facts."""
        if not text.strip():
            return []
        query=" "+re.sub(r"[^\w]+"," ",text.casefold()).strip()+" "
        hits={}
        for eid, label, updated, label_category in self.entity_labels(campaign) if labels is None else labels:
            if category and label_category != category:
                continue
            if len(label)<2 or " "+label+" " not in query:
                continue
            score=(len(label),updated)
            if score>hits.get(eid,(-1,-1)):
                hits[eid]=score
        return sorted(hits,key=hits.get,reverse=True)[:limit]

    def resolve_reference(self, campaign, text, recent, entities, direct, source, scene=None):
        """Resolve only a uniquely supported recent antecedent."""
        pronoun = re.search(r"\b(he|him|his|she|her|hers|they|them|their)\b", text, re.I)
        place = re.search(r"\b(?:here|there|this (?:place|town|room|tavern)|that place)\b", text, re.I)
        category = "npc" if pronoun else "location" if place else None
        if category is None or any(entities[eid]["category"] == category for eid in direct if eid in entities):
            return None
        if source and source not in {category, "history"}:
            return None
        if scene and category == "location":
            locations = self.entities(campaign, self.matching_ids(campaign, scene["location"], category="location"))
            return next((e for e in locations if e["name"].casefold() == scene["location"].casefold()), None)
        active_ids = set(scene["actor_ids"]) if scene else None
        references = [turn["player"] + " " + turn["gm"] for turn in reversed(recent)]
        if scene and category == "npc" and len(scene["conversation"]) == 1:
            references.append(scene["conversation"][0])
        for reference in references:
            hits = self.matching_ids(campaign, reference, category=category)
            if active_ids is not None and category == "npc":
                hits = [eid for eid in hits if eid in active_ids]
            candidates = self.entities(campaign, hits)
            if pronoun:
                groups = ({"he", "him", "his", "male", "man"}, {"she", "her", "hers", "female", "woman"},
                          {"they", "them", "their", "nonbinary"})
                token = pronoun[1].casefold()
                compatible = next(group for group in groups if token in group)
                known = set().union(*groups)
                explicit, unknown = [], []
                for entity in candidates:
                    facts = entity["facts"]
                    identity = (facts.get("pronouns") or facts.get("gender", "")).casefold().replace("non-binary", "nonbinary")
                    tags = set(re.findall(r"[^\W_]+", identity))
                    if tags & compatible:
                        explicit.append(entity)
                    elif not tags & known:
                        unknown.append(entity)
                candidates = explicit or unknown
            if hits:
                return candidates[0] if len(candidates) == 1 else None
        return None

    def historical_fact_evidence(self, campaign, focus, entities, topic, historical):
        if not focus:
            return []
        with self.connect() as db:
            rows = db.execute("""
                SELECT entity_id,turn_id,kind,quote,speaker,property,value,accepted
                FROM memory_evidence WHERE campaign=? AND entity_id IN (
            """ + ",".join("?" for _ in focus) + """)
                AND quote!='' AND property NOT LIKE 'connection:%'
                AND kind IN ('observed','correction','npc_claim','rumour','assumption')
                ORDER BY turn_id DESC,id DESC LIMIT 48
            """, (campaign, *focus)).fetchall()
        names = {word for eid in focus if eid in entities
                 for label in [entities[eid]["name"], *entities[eid]["aliases"]] for word in event_terms(label)}
        terms = set(event_terms(topic)) - names
        selected = []
        seen = " ".join(event for event, _ in historical).casefold()
        for row in rows:
            entity = entities.get(row["entity_id"])
            if not entity or row["quote"].rstrip(".!?").casefold() in seen:
                continue
            if terms and not terms.intersection(event_terms(row["quote"] + " " + row["property"], limit=None)):
                continue
            kind = row["kind"]
            if kind in {"observed", "correction"}:
                equivalent = {key: value for raw, value in entity["facts"].items()
                              for key in [KEY_ALIASES.get(raw, raw)]}
                if not row["accepted"] or not equivalent.get(row["property"]) or equivalent[row["property"]] == row["value"]:
                    continue
                label = "Earlier correction" if kind == "correction" else "Earlier observation"
            else:
                label = EVENT_LABELS[kind] + (f" ({row['speaker']})" if row["speaker"] else "")
                if any(score["turn"] == row["turn_id"] and EVENT_LABELS[kind] in event
                       and contains(event, row["value"]) for event, score in historical):
                    continue
            text = f'{label}: “{row["quote"]}”'
            selected.append((text, {"source": "historical fact evidence", "turn": row["turn_id"], "score": 0.5}))
            seen += " " + row["quote"].casefold()
            if len(selected) == 2:
                break
        return selected

    def context(self, campaign, player, fallback=None, *, source=None, backend="sqlite", include_private=True,
                planned_destination=None):
        started = time.perf_counter()
        provider = self.event_search.embedder
        requests_before = provider.requests if isinstance(provider, LocalEmbeddings) else None
        scene_state = self.scenes.snapshot(campaign)
        destination = (planned_destination or travel_destination(player)) if source is None else ""
        if destination:
            with self.connect() as db:
                target = self.find_entity(db, campaign, "location", destination, include_alias=True)
            if target:
                destination = target["name"]
        intended_travel = bool(destination or (source is None and (planned_destination is not None or departure_intent(player))))
        moving = bool(scene_state and intended_travel
                      and (not destination or place_key(destination) != place_key(scene_state["location"])))
        recent = ([] if moving else scene_state["history"]) if scene_state else self.recent(campaign, fallback)
        history_budget = budget("CIRCE_HISTORY_CONTEXT_CHARS", 6000)
        history = list(reversed(fit(reversed(recent), history_budget)))
        recent_scene = " ".join(t["player"] + " " + t["gm"] for t in recent[-2:])
        category = source if source in {"npc", "location"} else None
        name_labels = self.entity_labels(campaign) if player.strip() or recent_scene or (scene_state and scene_state["location"]) else []
        direct = self.matching_ids(campaign, player, 6, category, labels=name_labels)
        recall = source == "history" or (source is None and bool(re.search(
            r"\b(?:remember|recall|reminisce|miss|think (?:about|back)|history with|"
            r"last (?:week|month|year)|what happened|campaign recap|(?:where|when) did we|"
            r"have we (?:met|seen|been)|we (?:learned|discovered|encountered))\b",
            player, re.I) or (direct and re.search(r"\bhistory of\b", player, re.I))))
        if scene_state:
            nearby = [] if moving else (
                (scene_state["actor_ids"][:6] if category != "location" else [])
                + (self.matching_ids(campaign, scene_state["location"], 1, "location", labels=name_labels) if category != "npc" else [])
            )
        else:
            nearby = self.matching_ids(campaign, recent_scene, 4, category, labels=name_labels)
        ids = list(dict.fromkeys(direct + nearby))
        entities = {e["id"]: e for e in self.entities(campaign, ids)}
        reference = None if moving else self.resolve_reference(campaign, player, recent, entities, direct, source, scene_state)
        focus = list(direct)
        ranks = {eid: (1.0, "name or alias") for eid in direct}
        if reference:
            eid = reference["id"]
            entities[eid] = reference
            focus.append(eid)
            ranks[eid] = (0.90, "resolved reference")
            if source is None:
                for neighbor in nearby:
                    if neighbor in entities and entities[neighbor]["category"] != reference["category"]:
                        ranks.setdefault(neighbor, (0.50, "recent scene"))
        elif source is None or not player.strip():
            for eid in nearby:
                ranks.setdefault(eid, (0.50, "recent scene"))

        # Include a known current location when a named or resolved NPC is the focus.
        if source is None and focus:
            locations = dict.fromkeys(
                link["name"] for eid in focus if eid in entities
                for link in entities[eid]["connections"]
                if link["kind"] == "located_at" and link["category"] == "location" and not link.get("incoming")
            )
            location_ids = list(dict.fromkeys(
                eid for name in list(locations)[:4] for eid in self.matching_ids(campaign, name, 1, "location", labels=name_labels)
            ))
            for entity in self.entities(campaign, location_ids):
                if entity["name"] in locations:
                    eid = entity["id"]
                    entities[eid] = entity
                    ranks.setdefault(eid, (0.55, "known location"))

        profile_mode = "keyword"
        # Targeted descriptions and history subjects can retrieve established profiles.
        if not focus and (category or recall or re.search(r"\b(?:who is|where is|tell me about|describe)\b", player, re.I)):
            terms = set(history_topics(player)) - {"location", "place", "person", "describe"}
            if terms and not re.search(r"\b(?:he|him|his|she|her|hers|they|them|their|here|there)\b", player, re.I):
                occupational = {"career", "occupation", "profession", "background", "job"}
                related = SEAFARING_TERMS if terms & SEAFARING_TERMS and (set(event_terms(player)) & occupational or category == "npc") else set()
                topics = terms
                lexical = sorted(topics | related)
                with self.connect() as db:
                    candidates = [r["id"] for r in db.execute("""
                        SELECT id FROM entities e WHERE campaign=? AND (? IS NULL OR category=?)
                        AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
                        AND EXISTS(SELECT 1 FROM facts f WHERE f.entity_id=e.id)
                        ORDER BY updated DESC,id DESC LIMIT 256
                    """, (campaign, category, category))]
                    if lexical:
                        matched = [r["id"] for r in db.execute("""
                            SELECT DISTINCT e.id FROM entities e JOIN facts f ON f.entity_id=e.id
                            WHERE e.campaign=? AND (? IS NULL OR e.category=?)
                            AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
                            AND (""" + " OR ".join("instr(lower(f.value),?) > 0" for _ in lexical) + """)
                            ORDER BY e.updated DESC,e.id DESC LIMIT 64
                        """, (campaign, category, category, *lexical))]
                        candidates = list(dict.fromkeys(matched + candidates))
                profiles = {}
                lookup = {}
                for entity in self.entities(campaign, candidates):
                    eid = entity["id"]
                    facts = prioritized_facts(entity["facts"], 16, 200)
                    labels = " ".join([entity["name"], *entity["aliases"], *entity["facts"].values()])
                    tokens = set(event_terms(labels, limit=None))
                    hits = topics & tokens
                    if related and related & tokens and entity["category"] == "npc":
                        hits |= topics & related
                    required = min(len(topics), max(2, (len(topics) + 1) // 2))
                    overlap = len(hits) / len(topics) if len(hits) >= required else 0
                    primary = ("occupation", "role", "background", "description", "affiliation")
                    document = [k.replace("_", " ") + ": " + facts[k]
                                for k in (*primary, *(key for key in facts if key not in primary)) if k in facts]
                    profiles[eid] = (f'{entity["category"]}: {entity["name"]}. ' + ". ".join(document))[:1200]
                    lookup[eid] = (entity, overlap)
                ordered = dict(sorted(profiles.items(), key=lambda item: lookup[item[0]][1], reverse=True))
                similarities = self.event_search.profile_scores(campaign, player, ordered)
                if provider and profiles:
                    # The embedding request may outlive a correction or identity change.
                    plausible = [eid for eid, (_, overlap) in lookup.items()
                                 if overlap or similarities.get(eid, 0) >= 0.64]
                    fresh = {entity["id"]:entity for entity in self.entities(campaign, plausible)}
                    lookup = {eid:value for eid, value in lookup.items() if fresh.get(eid) == value[0]}
                    similarities = {eid:score for eid, score in similarities.items() if eid in lookup}
                best = max(similarities.values(), default=0)
                for eid, (entity, overlap) in lookup.items():
                    semantic = similarities.get(eid, 0)
                    semantic_match = semantic >= max(0.64, best - 0.10)
                    if overlap or semantic_match:
                        eid = entity["id"]
                        entities[eid] = entity
                        rank = (0.40 + 0.35 * overlap + (0.24 * semantic if semantic_match else 0),
                                "semantic facts" if semantic_match else "matching facts")
                        ranks[eid] = max(ranks.get(eid, (0, "")), rank)
                        if semantic_match:
                            profile_mode = "hybrid"
                if recall:
                    focus.extend(eid for eid, rank in sorted(ranks.items(), key=lambda item: item[1][0], reverse=True)
                                 if rank[1] in {"semantic facts", "matching facts"})
                    focus = focus[:3]

        ranked = []
        entity_scores = {}
        for eid in sorted(ranks, key=lambda eid: ranks[eid][0], reverse=True):
            if eid not in entities or len(ranked) >= 6:
                continue
            entity = entities[eid]
            facts = prioritized_facts(entity["facts"], 12, 160)
            relevant = set(event_terms(player))
            if relevant and (category or focus):
                matching = {k: v[:160] for k, v in entity["facts"].items()
                            if relevant.intersection(event_terms(k + " " + v))}
                facts = dict(list((matching | facts).items())[:12])
            candidate = {"name": entity["name"], "category": entity["category"], "aliases": entity["aliases"][:6],
                         "facts": facts, "connections": entity["connections"][:6]}
            changing = [key for key in facts if key in entity["current"]]
            if changing:
                candidate["current_properties"] = changing
            ranked.append(candidate)
            entity_scores[(entity["category"], entity["name"])] = {
                "name": entity["name"], "source": entity["category"], "score": round(ranks[eid][0], 3),
                "reason": ranks[eid][1],
            }

        historical = []
        mode = "keyword"
        lance = self.event_search.lance if backend == "lancedb" else None
        if lance:
            lance.ensure(campaign)
        elif self.event_search.lance and source is None:
            self.event_search.lance.deactivate(campaign)
        contextual_history = (lance and source is None and not moving and len(history_topics(player)) >= 2)
        if recall or contextual_history:
            labels = [label for eid in focus if eid in entities
                      for label in [entities[eid]["name"], *entities[eid]["aliases"][:4]]]
            query = player + (" " + reference["name"] if reference else "")
            scene_labels = (*scene_state["conversation"], scene_state["location"]) if scene_state else ()
            historical, mode = self.event_search.search(campaign, query, labels, backend=backend,
                                                        scene_labels=tuple(filter(None, scene_labels)),
                                                        contextual=not recall)
            if contextual_history and not recall:
                historical = historical[:2]
            if source == "history":
                additional = self.historical_fact_evidence(campaign, list(dict.fromkeys(focus)), entities, player, historical)
                historical = historical[:4 - len(additional)] + additional if additional else historical
        if profile_mode == "hybrid" and mode != "hybrid+lancedb":
            mode = "hybrid"
        hooks = []
        if include_private and source is None and not moving and not recall:
            with self.connect() as db:
                hooks = [r["private_hook"][:500] for r in db.execute(
                    """SELECT t.private_hook FROM turns t WHERE t.campaign=? AND t.processed=1
                    AND (? IS NULL OR EXISTS(SELECT 1 FROM campaign_scene_turns s WHERE s.turn_id=t.id AND s.scene_id=?))
                    ORDER BY t.id DESC LIMIT 2""",
                    (campaign, scene_state["id"] if scene_state else None, scene_state["id"] if scene_state else None)
                ) if r["private_hook"]]

        public = {"established_entities": [], "recent_events": [],
                  "retrieval_mode": "recollection" if recall else "current scene",
                  "context_note": "Recent mentions and resolved references are scene clues. Verify actual presence."}
        private = {"tentative_future_hooks": []}
        remaining = budget("CIRCE_MEMORY_CONTEXT_CHARS", 6500) - size(public) - size(private)
        if scene_state and source is None:
            scene_summary = {
                "current_location": scene_state["location"],
                "active_npcs": [] if moving else scene_state["actors"][:8],
                "conversation": [] if moving else scene_state["conversation"][:4],
                "open_events": [] if moving else [
                    row["topic"] for row in scene_state["open_events"] if row["scene_id"] == scene_state["id"]
                ][:4],
            }
            if moving:
                scene_summary["proposed_destination"] = destination
            if scene_state["in_transit"]:
                scene_summary["in_transit"] = True
            cost = size({"scene": scene_summary})
            if cost <= remaining:
                public["scene"] = scene_summary
                remaining -= cost
        if not moving and source in (None, "history"):
            confirmed = fit(self.encounters.evidence(campaign, player, scene_state["location"] if scene_state else "", focus),
                            max(2, remaining // 4))
            if confirmed:
                public["recent_events"] = confirmed
                remaining -= size(confirmed) - 2
        if historical:
            with self.connect() as db:
                historical = annotate_history(db, campaign, historical)
            event_budget = remaining if not ranked else remaining * 3 // 5 if source == "history" else remaining * 2 // 5
            events = fit([event for event, _ in historical], max(2, event_budget + 2))
            public["recent_events"] += events
            remaining -= size(events) - 2
        if source == "history":
            ranked = [entity for entity in ranked if entity_scores[entity["category"], entity["name"]]["reason"] != "recent scene"][:3]
        public["established_entities"] = fit(ranked, max(2, remaining + 2))
        remaining -= size(public["established_entities"]) - 2
        private["tentative_future_hooks"] = fit(hooks, max(2, remaining + 2))
        scores = [entity_scores[e["category"], e["name"]] for e in public["established_entities"]]
        event_scores = [score for event, score in historical if event in public["recent_events"]]
        sources = list(dict.fromkeys(
            (["recent scene"] if history and source is None else [])
            + [score["source"] for score in scores]
            + [score["source"] for score in event_scores]
            + (["private GM hooks"] if private["tentative_future_hooks"] else [])
        ))
        self.last_route[campaign] = {
            "mode": source or public["retrieval_mode"], "sources": sources, "ranking": mode,
            "retrieval_backend": "lancedb" if mode == "hybrid+lancedb" else "sqlite",
            "requested_backend": backend,
            "names": [e["name"] for e in public["established_entities"]],
            "history_events": len(event_scores), "scores": scores + event_scores,
            "ms": round((time.perf_counter() - started) * 1000, 1),
            "context_chars": size(public) + size(private) + (size(history) if source is None else 0),
        }
        if scene_state:
            self.last_route[campaign]["scene_id"] = scene_state["id"]
        self.last_route[campaign]["travel_intent"] = intended_travel
        if isinstance(provider, LocalEmbeddings) and (recall or profile_mode == "hybrid"):
            self.last_route[campaign]["embedding"] = (
                "cache reused" if mode == "hybrid" and provider.requests == requests_before else provider.last_status
            )
        return public, private, history

    def archive_hidden_notes(self,campaign):
        with self.connect() as db:
            rows=db.execute("SELECT e.category,e.name FROM entities e JOIN hidden_entities h ON h.entity_id=e.id WHERE e.campaign=?",(campaign,)).fetchall()
        for row in rows:
            path=self.player/CATEGORIES[row["category"]]/safe_name(campaign)/(safe_name(row["name"])+".md")
            if path.is_file() and generated(path.read_text(encoding="utf-8")):
                dest=self.base/"archived-notes"/"hidden"/safe_name(campaign)/CATEGORIES[row["category"]]/path.name
                dest.parent.mkdir(parents=True,exist_ok=True)
                if dest.exists():
                    import uuid
                    dest=dest.with_name(dest.stem+"-"+uuid.uuid4().hex[:8]+".md")
                shutil.move(str(path),str(dest))

    def command(self, campaign, text):
        edited = self.corrections.apply_command(campaign, text)
        if edited and self.event_search.lance:
            self.event_search.lance.refresh_if_active(campaign)
        if edited is not None:
            return edited
        correction = re.fullmatch(r"\(\s*(?:correct|retcon)\s+([^:()]+):\s*([\w ]+?)\s+is\s+([^()]+?)\s*\)", text, re.I)
        if correction:
            label, field, value = (part.strip() for part in correction.groups())
            with self.connect() as db:
                targets = [row for category in CATEGORIES
                           if (row := self.find_entity(db, campaign, category, label, include_alias=True))]
                if len(targets) != 1 or len(field) > 48 or len(value) > 350:
                    return "Use (correct NAME: PROPERTY is VALUE) with a uniquely known record."
                target = targets[0]
                db.execute("SAVEPOINT explicit_correction")
                turn_id = db.execute("""
                    INSERT INTO turns(campaign,player,gm,processed) VALUES(?,?,'',1)
                """, (campaign, text)).lastrowid
                self.apply_fact(db, campaign, target["id"], {"id": turn_id, "player": text, "gm": ""},
                                {"key": field, "value": value, "evidence": text}, [label, target["name"]],
                                True, [], [])
                if not db.execute("SELECT 1 FROM memory_evidence WHERE turn_id=? AND entity_id=? AND accepted=1",
                                  (turn_id, target["id"])).fetchone():
                    db.execute("ROLLBACK TO explicit_correction")
                    db.execute("RELEASE explicit_correction")
                    return "The wording did not support an exact correction. Use (correct NAME: PROPERTY is VALUE)."
                db.execute("RELEASE explicit_correction")
            self.worker.submit(self.export, campaign)
            return f"Corrected {target['name']}'s {field}."
        if re.fullmatch(r"\(\s*scene(?:\s+status)?\s*\)", text, re.I):
            scene = self.scenes.snapshot(campaign)
            if not scene:
                return "No tracked scene yet. Scene tracking starts with the next narrated exchange."
            events = [f"- #{row['id']} {row['topic']} (turn {row['source_turn']})" for row in scene["open_events"]]
            return "\n".join([
                f"Scene {scene['id']} (from turn {scene['started_turn']})",
                "Location: " + (scene["location"] or ("in transit" if scene["in_transit"] else "unconfirmed")),
                *(f"{level.title()}: {name}" for level,name in scene.get("place",{}).items()),
                "Active NPCs: " + (", ".join(scene["actors"]) or "none confirmed"),
                "Conversation: " + (", ".join(scene["conversation"]) or "none active"),
                *(["Conversation subject: " + scene["conversation_topic"]] if scene.get("conversation_topic") else []),
                "Unresolved campaign events: " + ("" if events else "none tracked"),
                *events,
            ])
        if re.fullmatch(r"\(\s*memory backups\s*\)", text, re.I):
            snapshots = daily_snapshots(self.base / "backups")
            keep = retention()
            policy = str(keep) + " daily snapshots" if keep else "keep all daily snapshots"
            latest = snapshots[0].name if snapshots else "none yet"
            return f"SQLite backups: {len(snapshots)} daily snapshots. Retention: {policy}. Latest: {latest}."
        if re.fullmatch(r"\(\s*memory route\s*\)",text,re.I):
            return "Last memory route: " + json.dumps(self.last_route.get(campaign,{}),ensure_ascii=False)
        if re.fullmatch(r"\(\s*memory conflicts\s*\)", text, re.I):
            with self.connect() as db:
                conflicts = db.execute("""
                    SELECT n.name,c.property,c.established_value,c.established_turn,c.disposition,
                           e.turn_id,e.kind,e.source,e.quote,e.value,p.source AS previous_source,
                           p.quote AS previous_quote
                    FROM memory_conflicts c JOIN memory_evidence e ON e.id=c.incoming_evidence
                    JOIN entities n ON n.id=c.entity_id AND n.campaign=c.campaign
                    LEFT JOIN memory_evidence p ON p.id=(
                        SELECT prior.id FROM memory_evidence prior WHERE prior.campaign=c.campaign
                        AND prior.entity_id=c.entity_id AND prior.property=c.property
                        AND prior.turn_id=c.established_turn AND prior.value=c.established_value
                        AND prior.accepted=1 ORDER BY prior.id LIMIT 1
                    )
                    WHERE c.campaign=? AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=n.id)
                    ORDER BY c.id DESC LIMIT 10
                """, (campaign,)).fetchall()
                identities = db.execute("""
                    SELECT n.name,e.quote,e.turn_id,e.source FROM memory_evidence e
                    JOIN entities n ON n.id=e.entity_id AND n.campaign=e.campaign
                    WHERE e.campaign=? AND e.kind='ambiguous_identity'
                    AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=n.id)
                    ORDER BY e.id DESC LIMIT 5
                """, (campaign,)).fetchall()
            lines = []
            for row in conflicts:
                previous = f'turn {row["established_turn"]}, {row["previous_source"] or "legacy"}'
                line = f'- {row["name"]} — {row["property"]}: {row["established_value"]} ({previous})'
                if row["previous_quote"]:
                    line += f' “{row["previous_quote"]}”'
                line += (f' / {row["value"]} (turn {row["turn_id"]}, {row["source"]}, '
                         f'{row["kind"]}, {row["disposition"]})')
                if row["quote"]:
                    line += f' “{row["quote"]}”'
                lines.append(line)
            lines.extend(f'- {r["name"]} — ambiguous identity (turn {r["turn_id"]}, {r["source"]}) “{r["quote"]}”'
                         for r in identities)
            return "\n".join(lines) if lines else "No recorded fact conflicts in this campaign."
        recall=re.fullmatch(r"\(\s*recall\s+(.+?)\s*\)",text,re.I)
        if recall:
            target=recall[1]
            public,_,_=self.context(campaign,target,source="history")
            answer = render_recollection(public, target)
            return "Recall: " + target + "\n" + answer if answer else "No matching established memory for "+target+"."
        hidden = re.fullmatch(r"\(\s*(hide|restore)\s+npc\s+(.+?)(?:\s+from\s+([\w-]+))?\s*\)",text,re.I)
        if hidden:
            verb,name,world=hidden.groups()
            world=world or campaign
            with self.connect() as db:
                entity=self.find_entity(db,world,"npc",name.strip(),include_alias=True)
                if not entity:
                    return "No matching NPC in campaign "+world+"."
                if verb.lower()=="hide":
                    db.execute("INSERT OR IGNORE INTO hidden_entities(entity_id) VALUES(?)",(entity["id"],))
                else:
                    db.execute("DELETE FROM hidden_entities WHERE entity_id=?",(entity["id"],))
            self.export(world)
            return "✓ "+entity["name"]+(" hidden; record retained in SQLite." if verb.lower()=="hide" else " restored.")
        rename = re.fullmatch(r"\(\s*rename\s+npc\s+(.+?)\s+to\s+(.+?)\s*\)",text,re.I)
        if rename:
            old_name,new_name=(v.strip() for v in rename.groups())
            with self.connect() as db:
                old=self.find_entity(db,campaign,"npc",old_name,include_alias=True)
                if not old:
                    return "No matching NPC named "+old_name+"."
                new=self.find_entity(db,campaign,"npc",new_name)
                if new and new["id"]!=old["id"]:
                    self.merge(db,campaign,"npc",old,new)
                elif old["name"].casefold()!=new_name.casefold():
                    self.rename_entity(db, campaign, old, new_name)
            self.export(campaign)
            return "✓ "+old_name+" is now "+new_name+". Facts and aliases retained."
        match = re.fullmatch(r"\(\s*merge\s+npc\s+(.+?)\s+into\s+(.+?)\s*\)", text, re.I)
        if match:
            old_name, new_name = (x.strip() for x in match.groups())
            with self.connect() as db:
                old = self.find_entity(db,campaign,"npc",old_name)
                new = self.find_entity(db,campaign,"npc",new_name)
                if not old or not new:
                    return "Both NPC names must already exist. Use (known npcs) to check."
                if old["id"] == new["id"]:
                    return "These names already refer to the same NPC."
                self.merge(db,campaign,"npc",old,new)
            self.export(campaign)
            return f"✓ Merged {old_name} into {new_name}. Former note archived; alias retained."
        with self.connect() as db:
            if re.fullmatch(r"\(\s*(memory status|memory)\s*\)", text, re.I):
                turn_count, indexed = db.execute("SELECT COUNT(*),COALESCE(SUM(processed),0) FROM turns WHERE campaign=?", (campaign,)).fetchone()
                count = db.execute("SELECT COUNT(*) FROM entities WHERE campaign=?", (campaign,)).fetchone()[0]
                failed = db.execute("""
                    SELECT count(*) FROM memory_extraction_failures f JOIN turns t ON t.id=f.turn_id
                    WHERE t.campaign=? AND t.processed=0
                """, (campaign,)).fetchone()[0]
                groups, summaries = db.execute("""
                    SELECT count(DISTINCT g.id),count(m.turn_id) FROM memory_event_groups g
                    JOIN memory_event_members m ON m.group_id=g.id WHERE g.campaign=?
                """, (campaign,)).fetchone()
                return (f"Memory: {turn_count} saved exchanges, {indexed} indexed, {count} known entities. "
                        f"{turn_count-indexed} pending ({failed} awaiting retry). "
                        f"{summaries} event summaries in {groups} groups. SQLite file: {self.db.stat().st_size} bytes. "
                        f"Player notes: {self.player}")
            if re.fullmatch(r"\(\s*(show (my )?known npcs|known npcs)\s*\)", text, re.I):
                names = [e["name"] for e in self.entities(campaign) if e["category"] == "npc"]
                return "Known NPCs:\n" + "\n".join("- " + n for n in names) if names else "No NPCs indexed yet."
            if re.fullmatch(r"\(\s*(recap( the campaign)?|campaign recap)\s*\)", text, re.I):
                public, _, _ = self.context(campaign, "", source="history")
                answer = render_recollection(public)
                return "Recent campaign events:\n" + answer if answer else "No campaign events indexed yet."
        return None

    def record(self, campaign, player, gm, extractor, *, scene_metadata=None, exchange=None, clock=None):
        with self.connect() as db:
            turn_id = self.store_turn(db, campaign, player, gm, scene_metadata=scene_metadata)
            stamp_turn(db, turn_id, clock)
            if exchange is not None:
                db.execute("INSERT INTO campaign_exchanges VALUES(?,?,?,?,?)", (turn_id,*exchange))
            projection = None if scene_metadata is None else db.execute("""
                SELECT s.id,s.location,s.in_transit,u.movement,f.speaker
                FROM campaign_scene_turns t JOIN campaign_scenes s ON s.id=t.scene_id
                JOIN campaign_scene_updates u ON u.turn_id=t.turn_id
                LEFT JOIN campaign_scene_focus f ON f.scene_id=s.id
                WHERE t.turn_id=?
            """, (turn_id,)).fetchone()
        if scene_metadata is not None:
            print("Scene persistence:", json.dumps({
                "campaign": campaign, "turn": turn_id, "committed": dict(projection) if projection else None
            }), flush=True)
        self.queue_extraction(turn_id, extractor)
        return turn_id

    def store_turn(self, db, campaign, player, gm, *, scene_metadata=None):
        turn_id = db.execute("INSERT INTO turns(campaign,player,gm) VALUES(?,?,?)", (campaign, player, gm)).lastrowid
        db.execute("SAVEPOINT scene_projection")
        try:
            self.scenes.record(db, campaign, turn_id, player, gm, scene_metadata)
            self.project_introduction(db, campaign, turn_id, player, gm)
        except Exception as error:
            db.execute("ROLLBACK TO scene_projection")
            print(f"Scene projection deferred for turn {turn_id}: {error}", flush=True)
        finally:
            db.execute("RELEASE scene_projection")
        return turn_id

    def project_introduction(self, db, campaign, turn_id, player, gm):
        introduction = named_introduction(player, gm)
        if not introduction:
            return
        scene = self.scenes.active(db, campaign)
        if not scene or scene["last_turn"] != turn_id:
            return
        canonical, proof = introduction.name, introduction.evidence
        labels = tuple(dict.fromkeys((canonical, *introduction.aliases)))
        focus = db.execute("SELECT speaker,turn_id FROM campaign_scene_focus WHERE scene_id=?", (scene["id"],)).fetchone()
        role = introduction.role or (focus["speaker"] if focus and (
            focus["turn_id"] == turn_id or evidence_span(gm, focus["speaker"])
        ) else "")
        role_pattern = re.compile(r"(?i:the|an?) [a-z][\w -]{0,70}")
        role_match = role_pattern.fullmatch(role)
        if not role_match:
            previous = db.execute("""
                SELECT json_extract(s.payload,'$.speaker') AS speaker
                FROM campaign_scene_turns t JOIN campaign_scene_signals s ON s.turn_id=t.turn_id
                WHERE t.scene_id=? AND t.turn_id<? AND json_extract(s.payload,'$.conversation') IS NOT NULL
                ORDER BY t.turn_id DESC LIMIT 1
            """, (scene["id"], turn_id)).fetchone()
            if previous and role_pattern.fullmatch(previous["speaker"] or "") and evidence_span(gm, previous["speaker"]):
                role = previous["speaker"]
                role_match = True
        placeholders = ",".join("?" for _ in labels)
        candidates = db.execute(f"""
            SELECT DISTINCT e.* FROM entities e LEFT JOIN aliases a ON a.entity_id=e.id
            WHERE e.campaign=? AND e.category='npc'
            AND (e.name IN ({placeholders}) OR a.alias IN ({placeholders}))
        """, (campaign, *labels, *labels)).fetchall()
        placeholder = self.find_entity(db, campaign, "npc", role) if role_match else None
        if placeholder and not db.execute("SELECT 1 FROM campaign_scene_actors WHERE scene_id=? AND entity_id=? AND present=1",
                                          (scene["id"], placeholder["id"])).fetchone():
            placeholder = None
        if len(candidates) > 1 or (candidates and placeholder):
            return
        if candidates and not db.execute("""
            SELECT 1 FROM campaign_scene_actors a JOIN campaign_scenes s ON s.id=a.scene_id
            WHERE a.entity_id=? AND a.present=1 AND (s.id=? OR (s.campaign=? AND s.ended_turn=?))
        """, (candidates[0]["id"], scene["id"], campaign, turn_id)).fetchone():
            return
        if candidates or placeholder:
            entity = candidates[0] if candidates else placeholder
            if db.execute("SELECT 1 FROM hidden_entities WHERE entity_id=?", (entity["id"],)).fetchone():
                return
            if placeholder:
                # The description is local to this encounter and cannot identify future sailors.
                db.execute("UPDATE entities SET name=? WHERE id=?", (canonical, entity["id"]))
            else:
                canonical = entity["name"]
            eid = entity["id"]
        else:
            db.execute("UPDATE entity_id_sequence SET last_id=max(last_id,(SELECT COALESCE(max(id),0) FROM entities))+1 WHERE id=1")
            eid = db.execute("""
                INSERT INTO entities(id,campaign,category,name,updated,first_encounter)
                SELECT last_id,?,?,?,?,? FROM entity_id_sequence WHERE id=1 RETURNING id
            """, (campaign, "npc", canonical, turn_id, turn_id)).fetchone()[0]
        for label in labels:
            if label.casefold() != canonical.casefold():
                db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (eid, label))
        signal = {**(self.scenes.signal(db, turn_id) or {}), "conversation": "focus",
                  "speaker": canonical, "conversation_evidence": proof, "introduced_entity": eid,
                  "introduced_role": role if role_match else ""}
        db.execute("INSERT OR REPLACE INTO campaign_scene_signals VALUES(?,?)", (turn_id, json.dumps(signal)))
        self.scenes.project_focus(db, scene["id"], turn_id, scene["step"])
        db.execute("""
            INSERT INTO campaign_scene_actors VALUES(?,?,1,?,?)
            ON CONFLICT(scene_id,entity_id) DO UPDATE SET present=1,last_turn=excluded.last_turn,
                conversation_step=excluded.conversation_step
        """, (scene["id"], eid, turn_id, scene["step"]))
        print(f"Scene introduction: turn={turn_id}, entity={eid}, name={canonical}", flush=True)

    def repair_scene(self, campaign, turn_id, assessor):
        """Review a saved exchange outside the writer transaction, then commit if still current."""
        with self.connect() as db:
            scene = self.scenes.active(db, campaign)
            row = db.execute("""
                SELECT t.player,t.gm,m.step FROM turns t JOIN campaign_scene_turns m ON m.turn_id=t.id
                WHERE t.id=? AND t.campaign=? AND m.scene_id=?
            """, (turn_id, campaign, scene["id"] if scene else None)).fetchone()
        if not row or row["step"] < scene["step"] - 3:
            return "Choose one of the last four exchanges in the current scene."
        introduction = turn_id == scene["last_turn"] and named_introduction(row["player"], row["gm"])
        proposal = {} if introduction else assessor(row["player"], row["gm"], scene["location"])
        if not validate_scene(row["gm"], proposal) and not introduction:
            return f"No supported scene change found in turn {turn_id}."
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self.scenes.active(db, campaign)
            if not current or (current["id"], current["last_turn"]) != (scene["id"], scene["last_turn"]):
                return "The scene changed during review. No repair was applied."
            self.scenes.save_signal(db, turn_id, row["gm"], proposal)
            self.scenes.reconcile(db, campaign, turn_id, repair=True)
            self.project_introduction(db, campaign, turn_id, row["player"], row["gm"])
        return f"Reviewed saved turn {turn_id}.\n" + self.command(campaign, "(scene status)")

    def queue_extraction(self, turn_id, extractor):
        with self.pending_lock:
            if turn_id in self.queued_turns:
                return False
            self.queued_turns.add(turn_id)
            try:
                work = self.worker.submit(self.index, turn_id, extractor)
            except RuntimeError:
                self.queued_turns.discard(turn_id)
                raise

        def finish(_):
            with self.pending_lock:
                self.queued_turns.discard(turn_id)

        work.add_done_callback(finish)
        return True

    def retry_pending(self, extractor, campaign=None, *, for_campaign=None):
        with self.connect() as db:
            rows = db.execute("""
                SELECT id,campaign FROM turns WHERE processed=0 AND (? IS NULL OR campaign=?) ORDER BY id
            """, (campaign, campaign)).fetchall()
        return len(rows), sum(self.queue_extraction(row["id"], for_campaign(row["campaign"]) if for_campaign else extractor)
                              for row in rows)

    def portrait_candidates(self, campaign, turn_id):
        with self.connect() as db:
            turn = db.execute("SELECT processed FROM turns WHERE campaign=? AND id=?", (campaign, turn_id)).fetchone()
            if not turn or not turn["processed"]:
                return None
            ids = [row["id"] for row in db.execute("""
                SELECT id FROM entities WHERE campaign=? AND first_encounter=? AND category='npc'
                ORDER BY id LIMIT 8
            """, (campaign, turn_id))]
        return self.entities(campaign, ids)

    def recover(self, extractor, *, for_campaign=None):
        with self.connect() as db:
            campaigns = db.execute("SELECT DISTINCT campaign FROM turns WHERE processed=1").fetchall()
        for campaign in campaigns:
            self.worker.submit(self.export, campaign["campaign"])
        self.retry_pending(extractor, for_campaign=for_campaign)

    def apply_fact(self, db, campaign, eid, turn, fact, labels, correction, other_names, entries, *, identity_uncertain=False):
        if not isinstance(fact, dict) or not isinstance(fact.get("key"), str) or not isinstance(fact.get("value"), str):
            return
        given_key = re.sub(r"[^a-z0-9_]+", "_", plain(fact["key"], 48).lower()).strip("_")
        key = KEY_ALIASES.get(given_key, given_key)
        value = plain(fact["value"])
        if not key or not value:
            return
        equivalent = [key, *(alias for alias, canonical in KEY_ALIASES.items() if canonical == key)]
        previous = db.execute(
            "SELECT key,value,turn_id,scope FROM facts WHERE entity_id=? AND key IN ("
            + ",".join("?" for _ in equivalent) + ") ORDER BY turn_id DESC, key LIMIT 1",
            (eid, *equivalent),
        ).fetchone()
        scope = fact_scope(key, previous["scope"] if previous else fact.get("scope"))
        proof, supported = validate_fact(
            fact, value, turn["gm"], turn["player"], correction, labels, scope == "current", other_names,
        )
        if not proof:
            return
        if proof.kind == "npc_claim":
            attributed = next((entry.speaker for entry in entries if entry.kind == "npc_claim"
                               and contains(entry.quote, value) and contains(proof.quote, entry.quote.rstrip(".!?"))), "")
            proof = proof._replace(speaker=attributed)
        differs = previous and previous["value"].casefold() != value.casefold()
        disposition = None
        if previous and (differs or proof.kind == "negated"):
            if identity_uncertain and proof.kind != "correction":
                disposition = "identity uncertain"
            elif not supported:
                disposition = proof.kind
            elif previous["turn_id"] >= turn["id"]:
                disposition = "out of order"
            elif proof.kind == "correction":
                disposition = "corrected"
            elif scope == "stable":
                disposition = "stable conflict"
        accepted = supported and (not identity_uncertain or proof.kind == "correction") and disposition in {None, "corrected"}
        evidence_id = save_evidence(db, campaign, turn["id"], proof, entity=eid, key=key, value=value, accepted=accepted)
        if disposition:
            save_conflict(db, campaign, eid, key, previous, evidence_id, disposition)
        if not accepted or (previous and previous["turn_id"] >= turn["id"]):
            return
        if previous and (differs or scope == "current") and not db.execute("""
            SELECT 1 FROM memory_evidence WHERE campaign=? AND entity_id=? AND property=? AND turn_id=? AND accepted=1
        """, (campaign, eid, key, previous["turn_id"])).fetchone():
            save_evidence(db, campaign, previous["turn_id"], Evidence("legacy", "legacy", ""),
                          entity=eid, key=key, value=previous["value"], accepted=True)
        if not previous or differs or scope == "current":
            db.execute("""
                INSERT INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)
                ON CONFLICT(entity_id,key) DO UPDATE SET value=excluded.value,turn_id=excluded.turn_id,scope=excluded.scope
            """, (eid, previous["key"] if previous else key, value, turn["id"], scope))

    def apply_connection(self, db, campaign, eid, turn, kind, target, proof):
        latest = db.execute("SELECT max(turn_id) FROM connections WHERE source=? AND kind=?", (eid, kind)).fetchone()[0]
        if kind in CURRENT_RELATIONS and latest is not None and latest > turn["id"]:
            return
        if kind in CURRENT_RELATIONS:
            db.execute("DELETE FROM connections WHERE source=? AND kind=? AND target!=?", (eid, kind, target["id"]))
        db.execute("""
            INSERT INTO connections VALUES(?,?,?,?) ON CONFLICT(source,target,kind)
            DO UPDATE SET turn_id=max(connections.turn_id,excluded.turn_id)
        """, (eid, target["id"], kind, turn["id"]))
        if proof:
            save_evidence(db, campaign, turn["id"], proof, entity=eid, key="connection:" + kind,
                          value=target["name"], accepted=True)

    def index(self, turn_id, extractor):
        try:
            with self.connect() as db:
                turn = db.execute("SELECT * FROM turns WHERE id=?", (turn_id,)).fetchone()
            if not turn or turn["processed"]:
                return
            campaign = turn["campaign"]
            # Supply the archivist with prior public records and the actual preceding scene.
            with self.connect() as db:
                preceding = db.execute("""
                    SELECT player,gm FROM turns WHERE campaign=? AND id<? AND gm<>'' AND ltrim(player) NOT LIKE '(%'
                    ORDER BY id DESC LIMIT 3
                """, (campaign,turn_id)).fetchall()
                signal = self.scenes.signal(db, turn_id) or {}
            query = turn["player"] + " " + turn["gm"] + " " + " ".join(r["gm"] for r in preceding)
            ids=self.matching_ids(campaign,query,6)
            known=self.entities(campaign,ids)
            compact = [{"name": e["name"], "category": e["category"], "aliases": e["aliases"], "facts": prioritized_facts(e["facts"],12,160)} for e in known]
            payload = {"player": turn["player"], "gm": turn["gm"],
                       "preceding_scene": [{"player": row["player"][:800], "gm": row["gm"][:1000]}
                                           for row in reversed(preceding)], "known_entities": compact}
            prompt = EXTRACT_PROMPT
            if signal.get("introduced_entity"):
                payload["introduced_npc"] = {"name": signal["speaker"], "role": signal.get("introduced_role", ""),
                                             "evidence": signal["conversation_evidence"]}
                prompt += "\nUse introduced_npc.name for the identified participant. The role applies only to this exchange. Keep facts grounded in exact evidence."
            result = extractor(prompt, json.dumps(payload, ensure_ascii=False), FACT_SCHEMA)
            if not isinstance(result, dict) or not isinstance(result.get("entities"), list):
                raise ValueError("Invalid memory extraction")
            correction = bool(re.fullmatch(r"\s*\(\s*(?:correct|retcon)\b[\s\S]+\)\s*", turn["player"], re.I))
            visible = turn["player"] + "\n" + turn["gm"]
            prior = "\n".join(r["player"] + " " + r["gm"] for r in preceding)
            scene = turn["player"] + "\n" + prior
            spoken_turn = not re.fullmatch(r"\s*\([\s\S]*\)\s*", turn["player"])
            event, entries = public_event(result, turn["gm"], turn["player"], spoken_turn)
            known_names = [entity["name"] for entity in known]
            known_names.extend(plain(item.get("name"), 90) for item in result["entities"][:12] if isinstance(item, dict))
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                current = db.execute("SELECT processed,player,gm FROM turns WHERE id=?", (turn_id,)).fetchone()
                if not current or current["processed"] or (current["player"], current["gm"]) != (turn["player"], turn["gm"]):
                    return
                processed = []
                signal = self.scenes.signal(db, turn_id) or {}
                for entity in result["entities"][:12]:
                    if not isinstance(entity, dict) or entity.get("category") not in CATEGORIES:
                        continue
                    name = plain(entity.get("name"), 90)
                    if not name or name.casefold() in {"circe potion tester", "player", "unknown", "unnamed", "circe", os.environ.get("CIRCE_PLAYER_NAME","Morgana").casefold()}:
                        continue
                    category = entity["category"]
                    extracted_name = name
                    proposed = entity.get("aliases") or []
                    incoming = entity.get("facts") or []
                    if category == "npc":
                        role = signal.get("introduced_role", "")
                        if role and label_key(name) == label_key(role):
                            name = signal["speaker"]
                        else:
                            name = self.full_npc_name(db, campaign, name, turn["gm"], scene)
                    evidence = plain(entity.get("evidence"), 350)
                    contact = (category == "npc" and entity.get("relevance") in {"direct", "plot"}
                               and entity.get("importance") != "background"
                               and len(evidence) >= 5 and interacted([name, extracted_name], turn["player"], turn["gm"], evidence))
                    direct = self.find_entity(db,campaign,category,name)
                    existing = direct
                    if category == "npc" and not existing:
                        supported_aliases = self.npc_aliases(db, campaign, name, proposed[:8], incoming, turn["gm"], scene)
                        previous = [old for alias in supported_aliases
                                    if (old := self.find_entity(db, campaign, "npc", alias))]
                        if len(previous) == 1:
                            existing = self.rename_entity(db, campaign, previous[0], name)
                    if not existing:
                        candidate = self.find_entity(db,campaign,category,name,include_alias=True)
                        promoted = bool(candidate and category == "npc" and name.casefold().startswith(candidate["name"].casefold() + " ")
                                        and naming_evidence(name, candidate["name"], turn["gm"], scene))
                        if candidate and not promoted:
                            if category == "npc":
                                other = re.search(r"\b(?:another|a different|a second)\s+" + label_pattern(name), visible, re.I)
                                if not other and (correction or compatible_npc_facts(db, [candidate["id"]], incoming)):
                                    existing = candidate
                            elif re.search(label_pattern(candidate["name"]), visible + "\n" + prior, re.I):
                                existing = candidate
                    if category == "npc":
                        if existing and re.search(
                            r"\b(?:another|a different|a second|a new)\s+" + label_pattern(name), visible, re.I
                        ):
                            span = evidence_span(turn["gm"], name) or evidence_span(turn["player"], name)
                            if span:
                                role = "gm" if evidence_span(turn["gm"], name) else "player"
                                save_evidence(db, campaign, turn_id, Evidence("ambiguous_identity", role, span[1][:400]),
                                              entity=existing["id"], key="identity", value=name)
                            continue
                        if not existing:
                            known_aliases = db.execute("""
                                SELECT count(*) FROM aliases a JOIN entities e ON e.id=a.entity_id
                                WHERE e.campaign=? AND e.category='npc' AND a.alias=? COLLATE NOCASE
                            """, (campaign, name)).fetchone()[0]
                            generic = re.fullmatch(r"(?:a |an |the )?(?:unnamed |nameless )?"
                                                   r"(?:guard|sailor|patron|merchant|dockhand|bystander|stranger|soldier|bartender)s?",
                                                   name, re.I)
                            if known_aliases or not contact or generic:
                                continue
                    elif not existing and entity.get("importance") == "background":
                        continue
                    if existing:
                        canonical = existing
                    else:
                        db.execute("UPDATE entity_id_sequence SET last_id=max(last_id,(SELECT COALESCE(max(id),0) FROM entities))+1 WHERE id=1")
                        db.execute("""
                            INSERT INTO entities(id,campaign,category,name,updated)
                            SELECT last_id,?,?,?,? FROM entity_id_sequence WHERE id=1
                        """, (campaign,category,name,turn_id))
                        canonical = self.find_entity(db,campaign,category,name)
                    eid = canonical["id"]
                    db.execute("UPDATE entities SET updated=? WHERE id=?", (turn_id,eid))
                    # Consolidate only aliases supported by the scene.
                    permitted = list(self.npc_aliases(db, campaign, canonical["name"], proposed[:8],
                                                      incoming, turn["gm"], scene)) if category == "npc" else proposed[:8]
                    for label in permitted:
                        if not isinstance(label,str):
                            continue
                        alias = plain(label,90)
                        if not alias or alias.casefold() == canonical["name"].casefold():
                            continue
                        old = self.find_entity(db,campaign,category,alias)
                        if old and old["id"] != eid:
                            self.merge(db,campaign,category,old,canonical)
                        else:
                            db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (eid,alias))
                    labels = [canonical["name"], name, *permitted]
                    labels.extend(row["alias"] for row in db.execute("SELECT alias FROM aliases WHERE entity_id=?", (eid,)))
                    if eid == signal.get("introduced_entity") and signal.get("introduced_role"):
                        labels.append(signal["introduced_role"])
                    labels = list(dict.fromkeys(labels))
                    ambiguous_name = category == "npc" and db.execute("""
                        SELECT 1 FROM memory_evidence WHERE campaign=? AND entity_id=?
                        AND kind='ambiguous_identity' AND value=? COLLATE NOCASE LIMIT 1
                    """, (campaign, eid, extracted_name)).fetchone()
                    uncertain_identity = bool(category == "npc" and not correction and (
                        ambiguous_name or not compatible_npc_facts(db, [eid], incoming)
                    ))
                    if contact and not uncertain_identity:
                        db.execute("UPDATE entities SET first_encounter=? WHERE id=? AND first_encounter IS NULL", (turn_id, eid))
                    if isinstance(incoming, list):
                        for fact in incoming[:20]:
                            self.apply_fact(db, campaign, eid, turn, fact, labels, correction, known_names, entries,
                                            identity_uncertain=uncertain_identity)
                    if not uncertain_identity:
                        processed.append((eid, entity, labels))
                # Resolve links only after every entity in this turn has been saved.
                for eid, entity, labels in processed:
                    if not db.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone():
                        canonical = self.find_entity(db, campaign, entity["category"], plain(entity.get("name"), 90), include_alias=True)
                        if not canonical:
                            continue
                        eid = canonical["id"]
                    for link in (entity.get("connections") or [])[:12]:
                        if not isinstance(link, dict) or link.get("kind") not in RELATION_TYPES or link.get("category") not in CATEGORIES:
                            continue
                        target_label = plain(link.get("name"), 90)
                        target = self.find_entity(db, campaign, link["category"], target_label, include_alias=True)
                        span = evidence_span(turn["gm"], link.get("evidence"))
                        kind = link["kind"]
                        if (not target or target["id"] == eid or not span
                                or classify_span(span[1], span[2]) != "observed"
                                or NEGATED.search(span[0]) or (kind in CURRENT_RELATIONS and PAST.search(span[0]))
                                or not any(contains(span[0], label) for label in labels)
                                or not contains(span[0], target_label)
                                or not connection_language(kind, span[0])):
                            continue
                        self.apply_connection(db, campaign, eid, turn, kind, target, Evidence("observed", "gm", span[0]))
                    if entity["category"] == "npc":
                        locations = db.execute("""
                            SELECT key,value FROM facts WHERE entity_id=? AND turn_id=?
                            AND key IN ('location','current_location','workplace')
                            ORDER BY key='current_location' DESC
                        """, (eid, turn_id)).fetchall()
                        applied = set()
                        for row in locations:
                            kind = "works_at" if row["key"] == "workplace" else "located_at"
                            target = self.find_entity(db, campaign, "location", row["value"], include_alias=True)
                            if target and kind not in applied:
                                self.apply_connection(db, campaign, eid, turn, kind, target, None)
                                applied.add(kind)
                for entry in entries:
                    save_evidence(db, campaign, turn_id, entry, value=entry.quote, accepted=entry.kind == "event")
                db.execute("UPDATE turns SET processed=1,event=?,private_hook=? WHERE id=?",
                           (event, plain(result.get("private_hook"), 600), turn_id))
                db.execute("DELETE FROM memory_extraction_failures WHERE turn_id=?", (turn_id,))
                db.execute("SAVEPOINT scene_reconciliation")
                try:
                    self.scenes.reconcile(db, campaign, turn_id, observations=result.get("scene_updates") or [])
                except Exception as error:
                    db.execute("ROLLBACK TO scene_reconciliation")
                    print(f"Scene reconciliation deferred for turn {turn_id}: {error}", flush=True)
                finally:
                    db.execute("RELEASE scene_reconciliation")
        except Exception as error:
            print(f"Memory indexing failed for turn {turn_id}; transcript saved: {error}", flush=True)
            try:
                with self.connect() as db:
                    db.execute("""
                        INSERT INTO memory_extraction_failures(turn_id,failures,error)
                        SELECT id,1,? FROM turns WHERE id=? AND processed=0
                        ON CONFLICT(turn_id) DO UPDATE SET failures=failures+1,error=excluded.error
                    """, (type(error).__name__, turn_id))
            except sqlite3.Error as audit_error:
                print(f"Could not record extraction failure for turn {turn_id}: {audit_error}", flush=True)
        else:
            print(f"Memory indexed turn {turn_id}.", flush=True)
            if self.event_search.lance:
                self.event_search.lance.refresh_if_active(campaign)
            try:
                self.export(campaign)
            except (OSError, ValueError, sqlite3.Error) as error:
                print(f"Obsidian export deferred for turn {turn_id}: {error}", flush=True)

    def export(self, campaign, force_art=False):
        with self.lock:
            self._export_locked(campaign, force_art)

    def _export_locked(self, campaign, force_art=False):
        # Public notes are generated exclusively from public transcripts and facts.
        # Private hooks are never passed to the player export.
        folder = safe_name(campaign)
        entities = self.entities(campaign)
        targets = {(e["category"], e["name"]): f"{CATEGORIES[e['category']]}/{folder}/{safe_name(e['name'])}" for e in entities}
        index_path = f"Hyperlinked campaign index/{folder}/Campaign Index"
        journal_path = f"Session journal/{folder}/Session Journal"
        # Compile the name-to-link map once, instead of once for every fact.
        raw=[]
        for e in entities:
            target=targets[(e["category"],e["name"])]
            raw.extend((name,target,e["name"]) for name in [e["name"]]+e["aliases"] if len(name)>=3)
        by_label={}
        for name,path,canonical in raw:
            by_label.setdefault(name.casefold(),[]).append((name,path,canonical))
        candidates=[items[0] for items in by_label.values() if len({item[1] for item in items})==1]
        candidates.sort(key=lambda x:-len(x[0]))
        lookup={name.casefold():(name,path,canonical) for name,path,canonical in candidates}
        regex=re.compile(r"(?<!\w)(?:"+"|".join(re.escape(name) for name,_,_ in candidates)+r")(?!\w)",re.I) if candidates else None
        link_signature=hashlib.sha256(json.dumps(sorted(raw),ensure_ascii=False).encode()).hexdigest()
        def link_text(text,exclude=None):
            if not regex:
                return md(text)
            parts,start=[],0
            for hit in regex.finditer(str(text)):
                parts.append(md(str(text)[start:hit.start()]))
                _,path,canonical=lookup[hit.group().casefold()]
                parts.append(md(hit.group()) if canonical==exclude else "[["+self.link_prefix+path+"|"+safe_name(canonical)+"]]")
                start=hit.end()
            parts.append(md(str(text)[start:]))
            return "".join(parts)
        with self.lock:
            index = [metadata("index").rstrip(), "Campaign overview • automatically updated from player-visible events.", ""]
            self.archive_alias_notes(campaign,{(e["category"],e["name"].casefold()) for e in entities})
            self.archive_hidden_notes(campaign)
            for category, folder_name in CATEGORIES.items():
                members = [e for e in entities if e["category"] == category]
                if not members:
                    continue
                index.append("## " + folder_name)
                for entity in members:
                    name = entity["name"]
                    rel = targets[(category, name)]
                    index.append("- [[" + self.link_prefix + rel + "|" + safe_name(name) + "]]")
                    note_path=self.player/(rel+".md")
                    signature=hashlib.sha256(json.dumps([entity,link_signature],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                    cache_key=(campaign,entity["id"])
                    if not force_art and self._projection.get(cache_key)==signature and note_path.is_file():
                        continue
                    lines = [metadata(category,entity["aliases"]).rstrip(), "**" + CATEGORIES[category] + "**", ""]
                    if entity["aliases"]:
                        lines.append("**Also known as:** " + ", ".join(md(a) for a in entity["aliases"]))
                        lines.append("")
                    if category in ("npc","location"):
                        try:
                            from circe_art import entity_art_links
                            portrait = entity_art_links(self,campaign,entity)
                            if portrait:
                                image_link, details_link = portrait
                                lines.extend(["## Portrait" if category=="npc" else "## Illustration", "![["+image_link+"]]", "[["+details_link+"|Image generation details]]", ""])
                        except (OSError,ValueError,ImportError) as error:
                            print("Could not link artwork:",error,flush=True)
                    stable = {k:v for k,v in entity["facts"].items() if k not in entity["current"]}
                    if stable:
                        lines.append("## Established facts")
                        lines.extend("- **" + md(k.replace("_"," ").title()) + ":** " + link_text(v,name) for k,v in stable.items())
                        lines.append("")
                    if entity["current"]:
                        lines.append("## Current circumstances")
                        lines.extend("- **" + md(k.replace("_"," ").title()) + ":** " + link_text(v,name) for k,v in entity["current"].items())
                        lines.append("")
                    if entity["connections"]:
                        lines.append("## Connections")
                        for reln in entity["connections"]:
                            target = targets.get((reln["category"],reln["name"]))
                            if target:
                                label = reln["kind"].replace("_"," ").capitalize()
                                if reln.get("incoming"):
                                    label += " (incoming)"
                                lines.append("- **" + label + ":** [[" + self.link_prefix + target + "|" + safe_name(reln["name"]) + "]]")
                        lines.append("")
                    lines.extend(["", "[[" + self.link_prefix + index_path + "|Campaign Index]]"])
                    atomic_write(note_path, "\n".join(lines) + "\n")
                    self._projection[cache_key]=signature
                index.append("")
            with self.connect() as db:
                events = db.execute("SELECT id,event FROM turns WHERE campaign=? AND event!='' ORDER BY id", (campaign,)).fetchall()
                hooks = db.execute("SELECT id,private_hook FROM turns WHERE campaign=? AND private_hook!='' ORDER BY id", (campaign,)).fetchall()
            index.append("- [[" + self.link_prefix + journal_path + "|Session Journal]]")
            atomic_write(self.player / (index_path + ".md"), "\n".join(index) + "\n")
            atomic_write(self.player / (journal_path + ".md"), metadata("journal") + "\n".join("- " + link_text(r["event"]) for r in events) + "\n")
            atomic_write(self.gm / "Future plot ideas" / folder / "GM Plans.md", metadata("gm-plans") + "Possible hooks only; not established facts.\n\n" + "\n".join("- " + md(r["private_hook"]) for r in hooks) + "\n")
