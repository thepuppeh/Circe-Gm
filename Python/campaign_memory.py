"""Persistent, campaign-scoped memory and Obsidian export for Circe."""
import json
import os
import re
import sqlite3
import shutil
import threading
import hashlib
import time
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, closing
from pathlib import Path
from memory_retrieval import EventSearch, LocalEmbeddings, budget, event_terms, fit, size

CATEGORIES = {"npc": "Characters", "location": "Locations", "faction": "Factions",
              "quest": "Quests", "lore": "Lore", "event": "Session journal"}
MUTABLE = {"location", "current_location", "status", "disposition", "relationship", "progress", "occupation", "allegiance", "mood", "clothing", "condition", "attitude", "activity", "current_activity", "reputation", "weather", "time_of_day", "lighting", "outfit", "armor", "scars"}
IDENTITY = {"hair", "hair_color", "eyes", "eye_color", "build", "appearance",
            "ancestry", "species", "heritage", "height", "face", "skin_color",
            "skin", "complexion", "fur_color", "scale_color", "feather_color",
            "markings", "distinguishing_features", "ears", "horns", "tail", "wings",
            "age", "gender", "physical_description", "personality", "background", "birthplace"}
VISUAL_PRIORITY = ("ancestry", "species", "heritage", "skin_color", "complexion",
                   "fur_color", "scale_color", "feather_color", "appearance",
                   "hair", "eyes", "build", "distinguishing_features",
                   "clothing", "location", "current_location")
KEY_ALIASES = {"race": "ancestry", "skin_colour": "skin_color", "skin_tone": "skin_color",
               "fur_colour": "fur_color", "scale_colour": "scale_color",
               "feather_colour": "feather_color", "hair_colour": "hair_color",
               "eye_colour": "eye_color"}

def prioritized_facts(facts, count, length):
    priority = {key:i for i,key in enumerate(VISUAL_PRIORITY)}
    return {k:v[:length] for k,v in sorted(facts.items(),key=lambda item:priority.get(item[0],len(priority)))[:count]}
RELATION_TYPES = {"located_at", "works_at", "lives_at", "member_of", "owns", "knows", "friend_of", "family_of", "ally_of", "rival_of", "enemy_of", "related_to", "part_of", "quest_at", "serves", "reports_to"}
CURRENT_RELATIONS = {"located_at", "works_at", "lives_at", "member_of"}
STOP = set("the a and or to of in on i me my it is am are was were you your this that with at for what who how can do as from about just have would could describe again".split())
SEAFARING_TERMS = {"nautical", "maritime", "seafaring", "sailing", "sailor", "seaman", "deckhand", "boatswain"}


def words(value):
    return {w for w in re.findall(r"[^\W_]+", str(value).casefold()) if len(w) > 2 and w not in STOP}


def label_pattern(label):
    return r"(?<!\w)" + re.escape(label) + r"(?!\w)"


def naming_evidence(name, alias, visible, prior):
    """Only join labels when the scene supplies a naming bridge."""
    visible = visible.replace("**", "").replace("__", "")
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
            speaker, quote = plain(claim.get("speaker"), 90), plain(claim.get("quote"), 150).strip(' "“”')
            if not speaker or len(quote) < 6:
                continue
            name, words = label_pattern(speaker), re.escape(quote)
            verb = (r"(?:says|said|claims?|claimed|reports?|reported|tells?|told|replies|replied|"
                    r"explains?|explained|recalls?|recalled|whispers?|whispered|murmurs?|murmured)")
            attribution = r"\s+(?:(?:then|quietly|softly|finally)\s+)?" + verb + r"\b"
            forward = name + attribution + r"(?:\s+(?:to you|you|that|you that))?\s*[:,]?\s*[\"“]?" + words
            quoted = r"[\"“]" + words + r"[,!?\.]?[\"”]\s*,?\s*"
            backward = quoted + "(?:" + name + attribution + "|" + verb + r"\s+" + name + ")"
            colon = name + r"\s*:\s*[\"“]?" + words
            if re.search(forward + "|" + backward + "|" + colon, narration, re.I):
                verified.append((speaker, quote))
    return list(dict.fromkeys(verified))


def public_event(result, narration, claims):
    """Keep witnessed outcomes separate from quoted or reported testimony."""
    event = plain(result.get("event"), 340)
    confirmation = plain(result.get("event_evidence"), 260)
    lines = [f'NPC claim ({speaker}): “{quote}”' for speaker, quote in claims]
    if event:
        speech = r"[\"“”]|\b(?:says|said|claim(?:s|ed)?|tells?|told|report(?:s|ed)?)\b"
        non_dialogue = re.sub(r'''"[^"]*"|“[^”]*”|‘[^’]*’|(?<!\w)'[^']+'(?!\w)''', " ", narration)
        spoken = any(re.search(label_pattern(confirmation), quote, re.I) for _, quote in claims) if confirmation else False
        witnessed = bool(confirmation and confirmation in non_dialogue and not spoken
                         and not re.search(speech, confirmation, re.I) and not re.search(speech, event, re.I)
                         and set(event_terms(confirmation)).intersection(event_terms(event)))
        repeated_claim = any(len(set(event_terms(quote)) & set(event_terms(event))) >=
                             max(1, len(set(event_terms(quote))) - 1) for _, quote in claims)
        if witnessed or not lines or (not repeated_claim and not re.search(speech, event, re.I)):
            lines.insert(0, ("Witnessed: " if witnessed else "") + event)
    included = []
    for line in dict.fromkeys(lines):
        if len(" ".join([*included, line])) <= 600:
            included.append(line)
    return " ".join(included)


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
        for part in re.split(r" (?=(?:NPC claim \(|Witnessed: ))", event):
            if not part.startswith(("Witnessed:", "NPC claim (")):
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
                            "category": {"type": "string", "enum": list(CATEGORIES)}
                        }, "required": ["kind", "name", "category"]
                    }},
                    "facts": {"type": "array", "items": {
                        "type": "object", "properties": {
                            "key": {"type": "string"}, "value": {"type": "string"}, "scope": {"type": "string", "enum": ["stable", "current"]}
                        }, "required": ["key", "value", "scope"]
                    }}
                }, "required": ["name", "category", "importance", "relevance", "evidence", "aliases", "connections", "facts"]
            }
        },
        "event": {"type": "string"},
        "event_evidence": {"type": "string"},
        "claims": {"type": "array", "items": {"type": "object", "properties": {
            "speaker": {"type": "string"}, "quote": {"type": "string"}
        }, "required": ["speaker", "quote"]}},
        "private_hook": {"type": "string"}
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
Create a NEW NPC record ONLY when the player directly addresses, approaches,
interacts with or explicitly requests information about that particular NPC, or
the NPC is directly involved in a concrete quest or significant event.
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
Include direct connections only when established: works_at, located_at,
friend_of, enemy_of, member_of, part_of, etc. Connect named NPCs to named
locations when their role or presence is established.
Set scope stable for identity, enduring traits, or lore. Set current for
mood, clothing, current location, relationship, quest progress or status.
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
reply. Do not copy claims into event or established entity facts.
Prefer concrete outcomes and discoveries over repeated greetings or conversation.
If appropriate, private_hook may be a SHORT possible future story direction,
not an established fact; otherwise leave it empty.
For explicit player OOC corrections record the corrected values only.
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
        self.lock = threading.RLock()
        if self.db.exists():
            backup = self.base / "circe-campaign.before-v4.sqlite3"
            if not backup.exists():
                original = sqlite3.connect(self.db)
                copy = sqlite3.connect(backup)
                try:
                    original.backup(copy)
                finally:
                    copy.close()
                    original.close()
        # SQLite's backup API includes committed WAL data. One snapshot per day.
        if self.db.exists():
            backup_dir = self.base / "backups"
            backup_dir.mkdir(exist_ok=True)
            daily = backup_dir / ("campaign-" + date.today().isoformat() + ".sqlite3")
            if not daily.exists():
                tmp = daily.with_suffix(".tmp")
                with closing(sqlite3.connect(self.db)) as source, closing(sqlite3.connect(tmp)) as target:
                    source.backup(target)
                tmp.replace(daily)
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
            """)
            columns = {r["name"] for r in db.execute("PRAGMA table_info(facts)")}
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

        model = os.environ.get("CIRCE_EMBED_MODEL", "").strip()
        self.event_search = EventSearch(self.connect, embedder or (LocalEmbeddings(model) if model else None))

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
            rows = db.execute("SELECT player,gm FROM turns WHERE campaign=? ORDER BY id DESC LIMIT 4", (campaign,)).fetchall()
        if not rows:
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
                if row["scope"] == "current":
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
        db.execute("UPDATE entity_id_sequence SET last_id=max(last_id,?) WHERE id=1", (source,))
        if category == "npc":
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
            if not existing or (fact["scope"] == "stable" and fact["turn_id"] < existing["turn_id"]) or (fact["scope"] == "current" and fact["turn_id"] > existing["turn_id"]):
                db.execute("INSERT OR REPLACE INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)", (target,fact["key"],fact["value"],fact["turn_id"],fact["scope"]))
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

    def matching_ids(self, campaign, text, limit=8, category=None):
        """Match complete names/aliases, not arbitrary words inside facts."""
        if not text.strip():
            return []
        # Read only lightweight labels. Facts and relationship data are loaded
        # only for matched IDs. Literal matching protects against substring hits.
        with self.connect() as db:
            rows = db.execute("""
              SELECT e.id,e.name AS label,e.updated,e.category FROM entities e
              WHERE e.campaign=? AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
              UNION ALL
              SELECT e.id,a.alias,e.updated,e.category FROM aliases a JOIN entities e ON e.id=a.entity_id
              WHERE e.campaign=? AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)
            """,(campaign,campaign)).fetchall()
        query=" "+re.sub(r"[^\w]+"," ",text.casefold()).strip()+" "
        hits={}
        for row in rows:
            if category and row["category"] != category:
                continue
            label=re.sub(r"[^\w]+"," ",row["label"].casefold()).strip()
            if len(label)<2 or " "+label+" " not in query:
                continue
            score=(len(label),row["updated"])
            if score>hits.get(row["id"],(-1,-1)):
                hits[row["id"]]=score
        return sorted(hits,key=hits.get,reverse=True)[:limit]

    def resolve_reference(self, campaign, text, recent, entities, direct, source):
        """Resolve only a uniquely supported recent antecedent."""
        pronoun = re.search(r"\b(he|him|his|she|her|hers|they|them|their)\b", text, re.I)
        place = re.search(r"\b(?:here|there|this (?:place|town|room|tavern)|that place)\b", text, re.I)
        category = "npc" if pronoun else "location" if place else None
        if category is None or any(entities[eid]["category"] == category for eid in direct if eid in entities):
            return None
        if source and source not in {category, "history"}:
            return None
        for turn in reversed(recent):
            scene = turn["player"] + " " + turn["gm"]
            hits = self.matching_ids(campaign, scene, category=category)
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

    def context(self, campaign, player, fallback=None, *, source=None):
        started = time.perf_counter()
        provider = self.event_search.embedder
        requests_before = provider.requests if isinstance(provider, LocalEmbeddings) else None
        recent = self.recent(campaign, fallback)
        history_budget = budget("CIRCE_HISTORY_CONTEXT_CHARS", 6000)
        history = list(reversed(fit(reversed(recent), history_budget)))
        recent_scene = " ".join(t["player"] + " " + t["gm"] for t in recent[-2:])
        category = source if source in {"npc", "location"} else None
        direct = self.matching_ids(campaign, player, 6, category)
        recall = source == "history" or (source is None and bool(re.search(
            r"\b(?:remember|recall|reminisce|miss|think (?:about|back)|history with|"
            r"last (?:week|month|year)|what happened|campaign recap|(?:where|when) did we|"
            r"have we (?:met|seen|been)|we (?:learned|discovered|encountered))\b",
            player, re.I) or (direct and re.search(r"\bhistory of\b", player, re.I))))
        nearby = self.matching_ids(campaign, recent_scene, 4, category)
        ids = list(dict.fromkeys(direct + nearby))
        entities = {e["id"]: e for e in self.entities(campaign, ids)}
        reference = self.resolve_reference(campaign, player, recent, entities, direct, source)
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
                eid for name in list(locations)[:4] for eid in self.matching_ids(campaign, name, 1, "location")
            ))
            for entity in self.entities(campaign, location_ids):
                if entity["name"] in locations:
                    eid = entity["id"]
                    entities[eid] = entity
                    ranks.setdefault(eid, (0.55, "known location"))

        profile_mode = "keyword"
        # Targeted descriptions and history subjects can retrieve established profiles.
        if not focus and (category or recall or re.search(r"\b(?:who is|where is|tell me about|describe)\b", player, re.I)):
            terms = set(event_terms(player)) - {"location", "place", "person", "describe"}
            if terms and not re.search(r"\b(?:he|him|his|she|her|hers|they|them|their|here|there)\b", player, re.I):
                occupational = {"career", "occupation", "profession", "background", "job"}
                related = SEAFARING_TERMS if terms & SEAFARING_TERMS and (terms & occupational or category == "npc") else set()
                topics = terms - occupational or terms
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
                    overlap = len(topics & tokens) / len(topics)
                    if related and not overlap and related & tokens and entity["category"] == "npc":
                        overlap = 1 / len(topics)
                    primary = ("occupation", "role", "background", "description", "affiliation")
                    document = [k.replace("_", " ") + ": " + facts[k]
                                for k in (*primary, *(key for key in facts if key not in primary)) if k in facts]
                    profiles[eid] = (f'{entity["category"]}: {entity["name"]}. ' + ". ".join(document))[:1200]
                    lookup[eid] = (entity, overlap)
                ordered = dict(sorted(profiles.items(), key=lambda item: lookup[item[0]][1], reverse=True))
                similarities = self.event_search.profile_scores(campaign, player, ordered)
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
            ranked.append(candidate)
            entity_scores[(entity["category"], entity["name"])] = {
                "name": entity["name"], "source": entity["category"], "score": round(ranks[eid][0], 3),
                "reason": ranks[eid][1],
            }

        historical = []
        mode = "keyword"
        if recall:
            labels = [label for eid in focus if eid in entities
                      for label in [entities[eid]["name"], *entities[eid]["aliases"][:4]]]
            query = player + (" " + reference["name"] if reference else "")
            historical, mode = self.event_search.search(campaign, query, labels)
        if profile_mode == "hybrid":
            mode = "hybrid"
        hooks = []
        if source is None:
            with self.connect() as db:
                hooks = [r["private_hook"][:500] for r in db.execute(
                    "SELECT private_hook FROM turns WHERE campaign=? AND processed=1 ORDER BY id DESC LIMIT 2",
                    (campaign,)) if r["private_hook"]]

        public = {"established_entities": [], "recent_events": [],
                  "retrieval_mode": "recollection" if recall else "current scene",
                  "context_note": "Recent mentions and resolved references are scene clues. Verify actual presence."}
        private = {"tentative_future_hooks": []}
        remaining = budget("CIRCE_MEMORY_CONTEXT_CHARS", 6500) - size(public) - size(private)
        if recall:
            event_budget = remaining if not ranked else remaining * 3 // 5 if source == "history" else remaining * 2 // 5
            events = fit([event for event, _ in historical], max(2, event_budget + 2))
            public["recent_events"] = events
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
            + (["campaign history"] if event_scores else [])
            + (["private GM hooks"] if private["tentative_future_hooks"] else [])
        ))
        self.last_route[campaign] = {
            "mode": source or public["retrieval_mode"], "sources": sources, "ranking": mode,
            "names": [e["name"] for e in public["established_entities"]],
            "history_events": len(event_scores), "scores": scores + event_scores,
            "ms": round((time.perf_counter() - started) * 1000, 1),
            "context_chars": size(public) + size(private) + (size(history) if source is None else 0),
        }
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
        if re.fullmatch(r"\(\s*memory route\s*\)",text,re.I):
            return "Last memory route: " + json.dumps(self.last_route.get(campaign,{}),ensure_ascii=False)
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
                return f"Memory: {turn_count} saved exchanges, {indexed} indexed, {count} known entities. Player notes: {self.player}"
            if re.fullmatch(r"\(\s*(show (my )?known npcs|known npcs)\s*\)", text, re.I):
                names = [e["name"] for e in self.entities(campaign) if e["category"] == "npc"]
                return "Known NPCs:\n" + "\n".join("- " + n for n in names) if names else "No NPCs indexed yet."
            if re.fullmatch(r"\(\s*(recap( the campaign)?|campaign recap)\s*\)", text, re.I):
                events = db.execute("SELECT event FROM turns WHERE campaign=? AND event!='' ORDER BY id DESC LIMIT 15", (campaign,)).fetchall()
                return "Recent campaign events:\n" + "\n".join("- " + r["event"] for r in reversed(events)) if events else "No campaign events indexed yet."
        return None

    def record(self, campaign, player, gm, extractor):
        with self.connect() as db:
            turn_id = db.execute("INSERT INTO turns(campaign,player,gm) VALUES(?,?,?)", (campaign, player, gm)).lastrowid
        self.worker.submit(self.index, turn_id, extractor)
        return turn_id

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

    def recover(self, extractor):
        with self.connect() as db:
            rows = db.execute("SELECT id FROM turns WHERE processed=0 ORDER BY id").fetchall()
            campaigns = db.execute("SELECT DISTINCT campaign FROM turns WHERE processed=1").fetchall()
        for campaign in campaigns:
            self.worker.submit(self.export, campaign["campaign"])
        for row in rows:
            self.worker.submit(self.index, row["id"], extractor)

    def index(self, turn_id, extractor):
        try:
            with self.connect() as db:
                turn = db.execute("SELECT * FROM turns WHERE id=?", (turn_id,)).fetchone()
            if not turn or turn["processed"]:
                return
            campaign = turn["campaign"]
            # Supply the archivist with prior public records and the actual preceding scene.
            with self.connect() as db:
                preceding = db.execute("SELECT player,gm FROM turns WHERE campaign=? AND id<? ORDER BY id DESC LIMIT 3", (campaign,turn_id)).fetchall()
            query = turn["player"] + " " + turn["gm"] + " " + " ".join(r["gm"] for r in preceding)
            ids=self.matching_ids(campaign,query,6)
            known=self.entities(campaign,ids)
            compact = [{"name": e["name"], "category": e["category"], "aliases": e["aliases"], "facts": prioritized_facts(e["facts"],12,160)} for e in known]
            result = extractor(EXTRACT_PROMPT, json.dumps({"player": turn["player"], "gm": turn["gm"], "preceding_scene": [{"player":r["player"][:800],"gm":r["gm"][:1000]} for r in reversed(preceding)], "known_entities": compact}, ensure_ascii=False), FACT_SCHEMA)
            if not isinstance(result, dict) or not isinstance(result.get("entities"), list):
                raise ValueError("Invalid memory extraction")
            correction = bool(re.match(r"\(\s*(correct|retcon|remember)\b", turn["player"], re.I))
            visible = turn["player"] + "\n" + turn["gm"]
            prior = "\n".join(r["player"] + " " + r["gm"] for r in preceding)
            scene = turn["player"] + "\n" + prior
            spoken_turn = not re.fullmatch(r"\s*\([\s\S]*\)\s*", turn["player"])
            visible_flat = plain(visible, 16000).casefold()
            narration = plain(turn["gm"], len(turn["gm"]))
            claims = verified_claims(result, narration)
            independent = narration
            for _, quote in claims:
                independent = re.sub(re.escape(quote), "", independent, flags=re.I)
            with self.connect() as db:
                processed = []
                for entity in result["entities"][:12]:
                    if not isinstance(entity, dict) or entity.get("category") not in CATEGORIES:
                        continue
                    name = plain(entity.get("name"), 90)
                    if not name or name.casefold() in {"circe potion tester", "player", "unknown", "unnamed", "circe", os.environ.get("CIRCE_PLAYER_NAME","Morgana").casefold()}:
                        continue
                    category = entity["category"]
                    proposed = entity.get("aliases") or []
                    incoming = entity.get("facts") or []
                    if category == "npc":
                        name = self.full_npc_name(db, campaign, name, turn["gm"], scene)
                    evidence = plain(entity.get("evidence"), 350).casefold()
                    supported = len(evidence) >= 5 and evidence in visible_flat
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
                    if not existing:
                        if entity.get("importance") == "background":
                            continue
                        if category == "npc":
                            if entity.get("relevance") not in ("direct","plot","requested") or not supported:
                                print("Memory skipped incidental NPC:",name,flush=True)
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
                    # Merge only aliases explicitly identified by the archivist as the same
                    # entity. Neither matching roles nor fuzzy text alone triggers a merge.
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
                    if category == "npc" and spoken_turn and supported and entity.get("relevance") in {"direct", "plot"}:
                        db.execute("UPDATE entities SET first_encounter=? WHERE id=? AND first_encounter IS NULL", (turn_id, eid))
                    if isinstance(entity.get("facts"), list):
                        for fact in entity["facts"][:20]:
                            if not isinstance(fact, dict):
                                continue
                            key = re.sub(r"[^a-z0-9_]+", "_", plain(fact.get("key"),48).lower()).strip("_")
                            key = KEY_ALIASES.get(key,key)
                            value = plain(fact.get("value"))
                            if not key or not value:
                                continue
                            if category == "npc" and not correction:
                                value_pattern = label_pattern(value)
                                known_labels = {name.casefold(), canonical["name"].casefold(), *(label.casefold() for label in permitted)}
                                if (any(speaker.casefold() in known_labels and re.search(value_pattern, quote, re.I)
                                        for speaker, quote in claims) and not re.search(value_pattern, independent, re.I)):
                                    continue
                            scope = "current" if key in MUTABLE or (key not in IDENTITY and fact.get("scope") == "current") else "stable"
                            previous = db.execute("SELECT scope FROM facts WHERE entity_id=? AND key=?", (eid,key)).fetchone()
                            if previous and previous["scope"] == "stable" and not correction:
                                scope = "stable"
                            if correction or scope == "current":
                                db.execute("INSERT INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?) ON CONFLICT(entity_id,key) DO UPDATE SET value=excluded.value,turn_id=excluded.turn_id,scope=excluded.scope", (eid,key,value,turn_id,scope))
                            else:
                                db.execute("INSERT OR IGNORE INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)", (eid,key,value,turn_id,scope))
                    processed.append((eid,entity))
                # Resolve links only after every entity in this turn has been saved.
                for eid,entity in processed:
                    if not db.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone():
                        canonical = self.find_entity(db, campaign, entity["category"], plain(entity.get("name"), 90), include_alias=True)
                        if not canonical:
                            continue
                        eid = canonical["id"]
                    for link in (entity.get("connections") or [])[:12]:
                        if not isinstance(link,dict) or link.get("kind") not in RELATION_TYPES or link.get("category") not in CATEGORIES:
                            continue
                        target = self.find_entity(db,campaign,link["category"],plain(link.get("name"),90),include_alias=True)
                        if not target or target["id"] == eid:
                            continue
                        kind = link["kind"]
                        if kind in CURRENT_RELATIONS:
                            db.execute("DELETE FROM connections WHERE source=? AND kind=? AND target!=?", (eid,kind,target["id"]))
                        db.execute("INSERT OR REPLACE INTO connections VALUES(?,?,?,?)", (eid,target["id"],kind,turn_id))
                    # A location fact can create an explicit connection even when the
                    # archivist didn't return a separate relationship field.
                    if entity["category"] == "npc":
                        for r in db.execute("SELECT key,value FROM facts WHERE entity_id=? AND key IN ('location','current_location','workplace')", (eid,)).fetchall():
                            target = self.find_entity(db,campaign,"location",r["value"],include_alias=True)
                            if target:
                                kind = "works_at" if r["key"] == "workplace" else "located_at"
                                db.execute("DELETE FROM connections WHERE source=? AND kind=? AND target!=?", (eid,kind,target["id"]))
                                db.execute("INSERT OR IGNORE INTO connections VALUES(?,?,?,?)", (eid,target["id"],kind,turn_id))
                event = public_event(result, narration, claims)
                db.execute("UPDATE turns SET processed=1,event=?,private_hook=? WHERE id=?", (event,plain(result.get("private_hook"),600),turn_id))
            self.export(campaign)
            print(f"Memory indexed turn {turn_id}.", flush=True)
        except Exception as error:
            print(f"Memory indexing failed for turn {turn_id}; transcript saved: {error}", flush=True)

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
