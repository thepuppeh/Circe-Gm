# SPDX-License-Identifier: AGPL-3.0-only
"""Derive the opening stock policy from established local and NPC facts."""
from hashlib import sha256
import json
import re


SPECIALIZATIONS = {
    "smith": {"smith", "blacksmith", "armorer", "armourer", "weaponsmith"},
    "apothecary": {"apothecary", "herbalist", "alchemist"},
    "outfitter": {"merchant", "shopkeeper", "trader", "outfitter", "peddler", "chandler"},
}
BUSINESSES = {"smith":("smithy","Smithy"),"outfitter":("outfitter","Outfitter"),"apothecary":("apothecary","Apothecary")}
LOCAL_FIELDS = ("region", "settlement", "settlement_type", "settlement_level", "population", "culture", "geography",
                "resources", "trade", "trade_connections", "prosperity", "wealth", "rarity_access",
                "merchant_professions")
SCHEMA = """
CREATE TABLE IF NOT EXISTS merchant_settlements (
    campaign TEXT NOT NULL, settlement TEXT NOT NULL, capacity TEXT NOT NULL,
    PRIMARY KEY (campaign,settlement));
CREATE TABLE IF NOT EXISTS discovered_merchants (
    campaign TEXT NOT NULL, npc INTEGER NOT NULL, settlement TEXT NOT NULL,
    name TEXT NOT NULL, shop TEXT NOT NULL, specialization TEXT NOT NULL, profile TEXT NOT NULL,
    PRIMARY KEY (campaign,npc));
CREATE INDEX IF NOT EXISTS merchant_discovery_settlement ON discovered_merchants(campaign,settlement,specialization);
CREATE TABLE IF NOT EXISTS foundry_npc_actors (
    campaign TEXT NOT NULL, npc INTEGER NOT NULL, actor_id TEXT NOT NULL, category TEXT NOT NULL,
    PRIMARY KEY (campaign,npc), UNIQUE(campaign,actor_id));
CREATE TABLE IF NOT EXISTS establishments (
    id INTEGER PRIMARY KEY, campaign TEXT NOT NULL, settlement TEXT NOT NULL,
    name TEXT COLLATE NOCASE NOT NULL, category TEXT NOT NULL, location TEXT NOT NULL,
    UNIQUE(campaign,settlement,name));
CREATE TABLE IF NOT EXISTS establishment_staff (
    campaign TEXT NOT NULL, npc INTEGER NOT NULL, establishment INTEGER NOT NULL REFERENCES establishments(id),
    PRIMARY KEY (campaign,npc));
CREATE INDEX IF NOT EXISTS establishment_staff_site ON establishment_staff(establishment);
INSERT OR IGNORE INTO establishments(campaign,settlement,name,category,location)
SELECT campaign,settlement,shop,CASE specialization WHEN 'smith' THEN 'smithy' ELSE specialization END,shop
FROM discovered_merchants WHERE trim(shop)<>'';
INSERT OR IGNORE INTO establishment_staff(campaign,npc,establishment)
SELECT d.campaign,d.npc,s.id FROM discovered_merchants d JOIN establishments s
 ON s.campaign=d.campaign AND s.settlement=d.settlement AND s.name=d.shop;
"""


def words(text):
    return set(re.findall(r"[^\W_]+", text.casefold()))


def specialization(npc):
    if not npc or not npc.get("id"):
        return ""
    facts = npc.get("grounding", {})
    profession = words(" ".join(facts.get(key,"") for key in ("occupation","role","duties")))
    return next((name for name, labels in SPECIALIZATIONS.items() if profession & labels), "")


def opening_profile(campaign, npc, local):
    facts = npc.get("grounding", {})
    context = {key:str(local[key])[:180] for key in LOCAL_FIELDS if local.get(key)}
    for key in ("culture","resources"):
        if not context.get(key) and facts.get(key):
            context[key] = facts[key][:180]
    scale = words(" ".join(context.get(key,"") for key in ("settlement","settlement_type","trade","trade_connections")))
    tier = 2 if scale & {"city","metropolis","capital"} else 1 if scale & {"town","port","borough"} else 0
    means = words(facts.get("wealth","") or context.get("prosperity","") or context.get("wealth",""))
    if means & {"rich","wealthy","prosperous","affluent"}:
        tier = min(3,tier + 1)
    if means & {"poor","struggling","impoverished","scarce"}:
        tier = max(0,tier - 1)
    access = words(" ".join((facts.get("rarity_access",""),context.get("rarity_access",""))))
    rarity = ["common", *(["uncommon"] if "uncommon" in access else []), *(["rare"] if "rare" in access else [])]
    seed = sha256(f"circe-merchant-v1\0{campaign}\0{npc['id']}".encode()).hexdigest()[:16]
    level = established_number(context.get("settlement_level",""))
    occupation = words(facts.get("occupation",""))
    craft = "armorer" if occupation & {"armorer","armourer"} else "weaponsmith" if "weaponsmith" in occupation else ""
    return {"version":1,"seed":seed,"specialization":specialization(npc),"context":context,"craft":craft,
            "wealthGp":(12,30,65,125)[tier],"stockBudgetCp":(1500,3500,8500,18000)[tier],
            "levelLimit":min(20,level) if level is not None else (1,2,4,6)[tier],"rarity":rarity}


def established_number(value):
    cleaned = str(value).strip().replace(",","")
    return int(cleaned) if re.fullmatch(r"\d{1,8}",cleaned) else None


def settlement_capacity(local):
    context = {key:str(local[key])[:180] for key in LOCAL_FIELDS if local.get(key)}
    scale = words(context.get("settlement_type",""))
    population = established_number(context.get("population",""))
    level = established_number(context.get("settlement_level",""))
    if population is not None:
        size = 1 if population < 100 else 3 if population < 1000 else 6 if population < 5000 else 10
        if level is not None:
            size = max(1,min(11,(size + min(12,1 + level // 2) + 1) // 2))
    elif level is not None:
        size = min(10,1 + level // 2)
    else:
        size = 8 if scale & {"city","metropolis","capital"} else 4 if scale & {"town","port"} else 2
    trade = words(" ".join(context.get(key,"") for key in ("trade","trade_connections","geography","prosperity")))
    size = max(0,min(12,size + bool(trade & {"prosperous","hub","port"}) - bool(trade & {"isolated","impoverished"})))
    declared = context.get("merchant_professions")
    resources = words(" ".join(context.get(key,"") for key in ("resources","culture","trade","trade_connections")))
    limits = {}
    for profile, labels in SPECIALIZATIONS.items():
        if declared:
            allowed = bool(words(declared) & (labels | {profile}))
        else:
            resource_match = resources & {"metal","iron","steel","mining","smithing"} if profile == "smith" else (
                resources & {"herbs","medicine","alchemy","medicinal"} if profile == "apothecary" else True)
            allowed = bool(resource_match or size >= (3 if profile == "smith" else 5))
            if not context:
                # Unknown geography shares a bounded campaign pool and does not invent local exclusions.
                allowed = True
        limits[profile] = min(size,max(1,size // 3)) if allowed else 0
    return {"version":1,"context":context,"merchantLimit":min(size,sum(limits.values())),"professionLimits":limits}


def ensure_settlement(db, campaign, settlement, local):
    db.execute("INSERT OR IGNORE INTO merchant_settlements VALUES(?,?,?)",
               (campaign,settlement,json.dumps(settlement_capacity(local))))


def register_shop(db, campaign, settlement, npc, name, profile):
    if not name or profile not in BUSINESSES:
        return
    category = BUSINESSES[profile][0]
    db.execute("INSERT OR IGNORE INTO establishments(campaign,settlement,name,category,location) VALUES(?,?,?,?,?)",
               (campaign,settlement,name,category,name))
    db.execute("""INSERT OR IGNORE INTO establishment_staff(campaign,npc,establishment)
                  SELECT ?,?,id FROM establishments WHERE campaign=? AND settlement=? AND name=?""",
               (campaign,npc,campaign,settlement,name))


def establishment_at(db, campaign, scene):
    place = scene.get("place") or {}
    labels = [scene.get("location",""),place.get("building","")]
    labels = [" " + " ".join(re.findall(r"[^\W_]+",label.casefold())) + " " for label in labels if label]
    if not labels or scene.get("in_transit"):
        return None
    surroundings = re.compile(r"\b(?:outside|near|beside|towards?|opposite|across from|next to)\b")
    if surroundings.search(labels[0]):
        return None
    scope = None
    if place.get("settlement"):
        from location_hierarchy import settlement_record
        scope,_ = settlement_record(db,campaign,place["settlement"])
    rows = db.execute("""SELECT s.*,a.npc FROM establishments s JOIN establishment_staff a ON a.establishment=s.id
                         JOIN entities e ON e.id=a.npc AND e.campaign=a.campaign
                         WHERE s.campaign=? AND (? IS NULL OR s.settlement=?)
                         AND NOT EXISTS(SELECT 1 FROM hidden_entities h WHERE h.entity_id=a.npc)""",
                      (campaign,scope,scope)).fetchall()
    identity = scene.get("establishment_id")
    matches = [row for row in rows if (row["id"] == identity if identity is not None else
               any(" " + " ".join(re.findall(r"[^\W_]+",value.casefold())) + " " in label
                   for label in labels for value in (row["name"],row["location"]) if value))]
    return dict(matches[0]) if len(matches) == 1 else None


def reserve_merchant(connect, campaign, npc, settlement, local, shop):
    """Reserve a durable slot before crossing the Foundry boundary; retries reuse it."""
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT profile FROM discovered_merchants WHERE campaign=? AND npc=?",
                              (campaign,npc["id"])).fetchone()
        if previous:
            return json.loads(previous["profile"])
        row = db.execute("SELECT capacity FROM merchant_settlements WHERE campaign=? AND settlement=?",
                         (campaign,settlement)).fetchone()
        capacity = json.loads(row["capacity"]) if row else settlement_capacity(local)
        if not row:
            db.execute("INSERT INTO merchant_settlements VALUES(?,?,?)",(campaign,settlement,json.dumps(capacity)))
        profile = specialization(npc)
        counts = dict(db.execute("""SELECT specialization,count(*) FROM discovered_merchants
                                 WHERE campaign=? AND settlement=? GROUP BY specialization""",(campaign,settlement)))
        if (sum(counts.values()) >= capacity["merchantLimit"] or
                counts.get(profile,0) >= capacity["professionLimits"].get(profile,0)):
            return None
        generation = {**opening_profile(campaign,npc,capacity["context"]),"settlementKey":settlement,"shop":shop}
        db.execute("INSERT INTO discovered_merchants VALUES(?,?,?,?,?,?,?)",
                   (campaign,npc["id"],settlement,npc["name"],shop,profile,json.dumps(generation)))
        register_shop(db,campaign,settlement,npc["id"],shop,profile)
        return generation


def linked_actor(db, campaign, npc):
    row = db.execute("SELECT actor_id FROM foundry_npc_actors WHERE campaign=? AND npc=?", (campaign,npc)).fetchone()
    return row[0] if row else None


def link_merchant(connect, campaign, npc, actor_id, seed):
    if (type(npc) is not int or npc < 1 or not isinstance(actor_id,str)
            or not re.fullmatch(r"[a-zA-Z0-9]{16}",actor_id)):
        raise ValueError("Foundry did not supply a valid merchant identity.")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        reservation = db.execute("""SELECT d.profile FROM discovered_merchants d
            JOIN entities e ON e.id=d.npc AND e.campaign=d.campaign
            WHERE d.campaign=? AND d.npc=? AND NOT EXISTS (
                SELECT 1 FROM hidden_entities h WHERE h.entity_id=e.id)""",(campaign,npc)).fetchone()
        if not reservation or json.loads(reservation["profile"]).get("seed") != seed:
            raise ValueError("The merchant does not match an active campaign reservation.")
        known = linked_actor(db,campaign,npc)
        if known and known != actor_id:
            raise ValueError("This NPC is already linked to a different Foundry actor.")
        if db.execute("SELECT 1 FROM foundry_npc_actors WHERE campaign=? AND actor_id=? AND npc<>?",
                      (campaign,actor_id,npc)).fetchone():
            raise ValueError("This Foundry actor is already linked to another NPC.")
        db.execute("INSERT OR IGNORE INTO foundry_npc_actors VALUES(?,?,?,'merchant')",(campaign,npc,actor_id))


def discover_merchant(connect, campaign, settlement, local, profile):
    """Find an established shop or materialize one requested profession inside its settlement cap."""
    if profile not in SPECIALIZATIONS or not local.get("settlement"):
        return None
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("""SELECT e.id,e.name,coalesce(s.name,d.shop) AS shop,d.specialization FROM discovered_merchants d
                              JOIN entities e ON e.id=d.npc AND e.campaign=d.campaign
                              LEFT JOIN establishment_staff a ON a.campaign=d.campaign AND a.npc=d.npc
                              LEFT JOIN establishments s ON s.id=a.establishment
                              WHERE d.campaign=? AND d.settlement=? AND d.specialization=?
                              AND NOT EXISTS (SELECT 1 FROM hidden_entities h WHERE h.entity_id=d.npc)
                              ORDER BY d.npc LIMIT 1""",(campaign,settlement,profile)).fetchone()
        if previous:
            return dict(previous)
        row = db.execute("SELECT capacity FROM merchant_settlements WHERE campaign=? AND settlement=?",
                         (campaign,settlement)).fetchone()
        capacity = json.loads(row["capacity"]) if row else settlement_capacity(local)
        if not row:
            db.execute("INSERT INTO merchant_settlements VALUES(?,?,?)",(campaign,settlement,json.dumps(capacity)))
        counts = dict(db.execute("""SELECT specialization,count(*) FROM discovered_merchants
                                 WHERE campaign=? AND settlement=? GROUP BY specialization""",(campaign,settlement)))
        if (sum(counts.values()) >= capacity["merchantLimit"] or
                counts.get(profile,0) >= capacity["professionLimits"].get(profile,0)):
            return None
        town = capacity["context"]["settlement"]
        profession, shop_kind = {
            "smith":("blacksmith","Smithy"),"outfitter":("outfitter","Outfitter"),"apothecary":("apothecary","Apothecary"),
        }[profile]
        shop = f"{town} {shop_kind}"
        name = f"{town}'s {profession}"
        serial = 2
        while db.execute("SELECT 1 FROM entities WHERE campaign=? AND category='npc' AND name=? COLLATE NOCASE",
                         (campaign,name)).fetchone():
            name = f"{town}'s {profession} {serial}"
            serial += 1
        npc_id = db.execute("""UPDATE entity_id_sequence SET last_id=max(last_id,
                             (SELECT coalesce(max(id),0) FROM entities))+1 WHERE id=1 RETURNING last_id""").fetchone()[0]
        db.execute("INSERT INTO entities(id,campaign,category,name,updated) VALUES(?,?,'npc',?,0)",
                   (npc_id,campaign,name))
        db.executemany("INSERT INTO facts(entity_id,key,value,turn_id) VALUES(?,?,?,0)",
                       ((npc_id,"occupation",profession),(npc_id,"shop",shop)))
        generation = {**opening_profile(campaign,{"id":npc_id,"grounding":{"occupation":profession}},capacity["context"]),
                      "settlementKey":settlement,"shop":shop}
        db.execute("INSERT INTO discovered_merchants VALUES(?,?,?,?,?,?,?)",
                   (campaign,npc_id,settlement,name,shop,profile,json.dumps(generation)))
        register_shop(db,campaign,settlement,npc_id,shop,profile)
        return {"id":npc_id,"name":name,"shop":shop,"specialization":profile}


def price_percent(npc):
    inclination = npc.get("inclination",0) if npc else 0
    traits = words(npc.get("grounding",{}).get("personality","")) if npc else set()
    adjustment = -5 if traits & {"generous","charitable"} else 5 if traits & {"greedy","miserly"} else 0
    mood = -10 if inclination >= 1 else 5 if inclination == -1 else 0
    return 100 + mood + adjustment
