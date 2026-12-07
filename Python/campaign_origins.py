# SPDX-License-Identifier: AGPL-3.0-only
"""Preview campaign beginnings without mutating an existing campaign."""
import hashlib
import json
import random
import re
import secrets


ORIGINS = {
    "wanderer": ("Wandering adventurer", "You arrive looking for a place to stay and an opportunity worth pursuing.", "travelling courier"),
    "noble": ("Disgraced noble", "Your title no longer opens doors. A local contact can tell you who still recognizes it.", "retired steward"),
    "mercenary": ("Mercenary", "Several locals are looking for help. They disagree on which job is worth taking.", "company quartermaster"),
    "prisoner": ("Prisoner", "A guard offers to hear your side of the story. What you tell them is up to you.", "watch officer"),
    "frontier": ("Frontier settler", "You reach a frontier community where neighbours are deciding what they need most.", "local surveyor"),
    "survivor": ("Survivor", "A local responder is collecting reports of a disaster. They're interested in anything you care to share.", "rescue coordinator"),
    "fugitive": ("Fugitive", "You have somewhere to catch your breath. A stranger nearby might know who has been asking questions.", "inn worker"),
    "estate": ("Inherited estate", "A letter says an estate has passed to you. You can look into it or leave it alone.", "estate caretaker"),
    "adventurer": ("Local opportunities", "People have been leaving requests for help. There is time to ask around and choose what interests you.", "notice keeper"),
    "governor": ("Newly appointed governor", "Your appointment is waiting to be made public. Several people want to speak with you before it is announced.", "council clerk"),
    "custom": ("Custom opening", "", ""),
}
ORIGIN_LOCATIONS = {
    "wanderer": ("Varisia", "Sandpoint"),
    "noble": ("Varisia", "Korvosa"),
    "mercenary": ("Brevoy", "Restov"),
    "prisoner": ("Cheliax", "Egorian"),
    "frontier": ("River Kingdoms", "Thornkeep"),
    "survivor": ("Andoran", "Falcon's Hollow"),
    "fugitive": ("Varisia", "Kaer Maga"),
    "estate": ("Ravounel", "Kintargo"),
    "adventurer": ("Isle of Kortos", "Otari"),
    "governor": ("River Kingdoms", "Daggermark"),
}
NAMES = ("Aven Reed", "Caro Venn", "Eda Flint", "Iven Sedge", "Kessa Linn", "Neris Vale", "Rian Fenn", "Tovin Ash")
HOOKS = (
    "Someone locally knows why a recent promise was broken. They are deciding whether to say anything.",
    "Two people are quietly looking for the same document. Their reasons are different.",
    "An old favour has come due. One of the people involved hopes to renegotiate it.",
)
MOTIVES = ("wants to keep a promise", "wants to stay out of an argument", "needs help resolving a local disagreement")


def text(value, limit, field, required=False):
    if not isinstance(value, str) or len(value.strip()) > limit or required and not value.strip():
        raise ValueError(f"Enter a valid {field}.")
    return " ".join(value.split())


def preview(data):
    template = data.get("template")
    seed = data.get("seed") or secrets.token_hex(8)
    if not isinstance(seed, str) or not re.fullmatch(r"[a-f0-9]{16}", seed):
        raise ValueError("Invalid origin seed.")
    rng = random.Random(seed)
    if template == "random":
        template = rng.choice(tuple(key for key in ORIGINS if key != "custom"))
    if not isinstance(template, str) or template not in ORIGINS:
        raise ValueError("Choose a campaign origin.")
    name, opening, role = ORIGINS[template]
    if template == "custom":
        region = text(data.get("region", ""), 100, "region")
        settlement = text(data.get("settlement", ""), 100, "settlement", True).rstrip(".!?")
        if not settlement:
            raise ValueError("Enter a valid settlement.")
        opening = text(data.get("opening", ""), 1500, "custom opening", True)
    else:
        region, settlement = ORIGIN_LOCATIONS[template]
    starting_date = text(data.get("starting_date", ""), 80, "starting date")
    tone = data.get("tone", "balanced")
    difficulty = data.get("difficulty", "standard")
    if tone not in ("light","balanced","grim") or difficulty not in ("forgiving","standard","challenging"):
        raise ValueError("Choose a supported tone and difficulty.")
    contact = {"name":rng.choice(NAMES),"role":role,"motivation":rng.choice(MOTIVES)} if role else None
    hook = rng.choice(HOOKS) if data.get("hooks") is True else ""
    location = f"{settlement}, {region}" if region else settlement
    narration = f"Your campaign begins in {location}. {opening}"
    if contact:
        narration += f" You could start by asking for {contact['name']}, a local {role}."
    draft = {"seed":seed,"template":template,"title":name,"region":region,"settlement":settlement,
             "starting_date":starting_date,"tone":tone,"difficulty":difficulty,"contact":contact,
             "opening":narration,"hook":hook}
    draft["fingerprint"] = hashlib.sha256(json.dumps(draft,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return draft


def status(memory, campaign):
    with memory.connect() as db:
        saved = db.execute("SELECT 1 FROM sqlite_master WHERE name='campaign_origins'").fetchone()
        row = db.execute("SELECT turn_id,draft FROM campaign_origins WHERE campaign=?",(campaign,)).fetchone() if saved else None
        if row:
            draft = json.loads(row["draft"])
            return {"opening":draft["opening"],"starting_date":draft["starting_date"],"turn":row["turn_id"]}
        if db.execute("SELECT 1 FROM turns WHERE campaign=? LIMIT 1",(campaign,)).fetchone() or memory.scenes.active(db,campaign):
            return {"active":True}
        return {}


def approve(memory, campaign, data):
    draft = preview(data)
    if data.get("fingerprint") != draft["fingerprint"]:
        raise ValueError("Preview the current choices before approving them.")
    with memory.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS campaign_origins(
                   campaign TEXT PRIMARY KEY, turn_id INTEGER NOT NULL, draft TEXT NOT NULL)""")
        saved = db.execute("SELECT turn_id,draft FROM campaign_origins WHERE campaign=?",(campaign,)).fetchone()
        if saved and json.loads(saved["draft"])["fingerprint"] == draft["fingerprint"]:
            return {"turn":saved["turn_id"],"opening":draft["opening"],"already_saved":True}
        if saved or db.execute("SELECT 1 FROM turns WHERE campaign=? LIMIT 1",(campaign,)).fetchone() or memory.scenes.active(db,campaign):
            raise ValueError("This campaign already has a scene or exchanges. Origins are for fresh campaigns.")
        turn = memory.store_turn(db,campaign,"Begin the campaign.",draft["opening"])
        place = {key:draft[key] for key in ("region","settlement") if draft[key]}
        scene = memory.scenes.active(db,campaign)
        if not scene:
            raise ValueError("The opening scene could not be established.")
        db.execute("UPDATE campaign_scenes SET location=? WHERE id=?",(draft["settlement"],scene["id"]))
        memory.scenes.store_place(db,campaign,scene["id"],place)
        contact = draft["contact"]
        private = " ".join(part for part in (draft["hook"],
            f"{contact['name']} {contact['motivation']}." if contact else "") if part)
        db.execute("UPDATE turns SET event=?,private_hook=?,processed=1 WHERE id=?",
                   (f"The campaign began in {draft['settlement']}.",private,turn))
        if contact:
            npc = db.execute("INSERT INTO entities(campaign,category,name,updated) VALUES(?,'npc',?,?)",
                             (campaign,contact["name"],turn)).lastrowid
            db.execute("INSERT INTO facts(entity_id,key,value,turn_id) VALUES(?,'occupation',?,?)",
                       (npc,contact["role"],turn))
        db.execute("INSERT INTO campaign_origins VALUES(?,?,?)",
                   (campaign,turn,json.dumps(draft,ensure_ascii=False)))
    return {"opening":draft["opening"],"turn":turn,"already_saved":False}
