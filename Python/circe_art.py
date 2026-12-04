# SPDX-License-Identifier: AGPL-3.0-only
"""Local ComfyUI image generation from player-known campaign facts."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from campaign_memory import CATEGORIES, safe_name, md, plain, metadata, generated, atomic_write, label_pattern
import artwork_profiles as profiles
import artwork_models as models
import portrait_metadata as generation_metadata

SERVER = "http://127.0.0.1:8188"
CHECKPOINT = os.environ.get("CIRCE_COMFY_CHECKPOINT", "v6.safetensors")
MAX_IMAGE = 24 * 1024 * 1024
LORA = os.environ.get("CIRCE_COMFY_LORA", "incase_style_v3-1_ponyxl_ilff.safetensors")
OLD_PORTRAIT_STYLE = ("2D anime-inspired comic character illustration, bold crisp lineart, thick tapered outlines, "
                      "graphic cel shading, hard-edged shadows, saturated rich colors, expressive stylized eyes, "
                      "clean shapes, detailed hair, strong graphic composition, waist-up character portrait, "
                      "simple contrasting background, fully clothed")
PORTRAIT_STYLE = ("semi-realistic digital illustration, natural facial proportions for the ancestry, "
                  "expressive realistic eyes, refined linework, smooth layered shading, detailed textures, "
                  "rich colours, cinematic lighting, soft rim light, waist-up fantasy character portrait, "
                  "atmospheric background, fully clothed")
PORTRAIT_QUALITY = "score_9, score_8_up, score_7_up, rating_safe, "
PORTRAIT_NEGATIVE = ", chibi, oversized eyes, exaggerated human facial proportions, flat colors, muddy colors, underexposed, photorealistic photograph, 3d render, nudity"

def portrait_prompt(visual, scene=""):
    return PORTRAIT_QUALITY + PORTRAIT_STYLE + ", " + visual + (", setting: " + scene if scene else "")

VISUAL = {"appearance","description","hair","hair_color","eyes","eye_color","build","ancestry","race","heritage","species","height","face","skin","skin_color","skin_colour","complexion","fur_color","scale_color","feather_color","age","gender","clothing","outfit","armor","occupation","profession","distinguishing_features","physical_description","markings","scars","horns","ears","tail","wings","architecture","landscape","environment","type","atmosphere","terrain","weather","physical_features","interior","exterior","color","size","features","region","culture","lighting","time_of_day"}
LOCATION_VISUAL = {"region","architecture","landscape","environment","atmosphere","terrain","weather","interior","exterior","culture","lighting","time_of_day","description"}
IDENTITY_PRIORITY = ("ancestry","race","species","heritage","skin_color","skin_colour","skin","complexion","fur_color","scale_color","feather_color","appearance","physical_description","hair","eyes","build","distinguishing_features")

def api(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(SERVER + path, data=body, headers={"Content-Type":"application/json"})
    try:
        with urlopen(req, timeout=8) as r:
            return json.load(r)
    except HTTPError as e:
        detail = e.read(1500).decode("utf-8", "replace")
        raise models.ComfyHTTPError(path, e.code, detail) from e

def checkpoint_list():
    info = api("/object_info/CheckpointLoaderSimple")
    return info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]

def lora_list():
    info = api("/object_info/LoraLoader")
    return info["LoraLoader"]["input"]["required"]["lora_name"][0]

def status():
    models = checkpoint_list()
    if CHECKPOINT not in models:
        return "ComfyUI is online, but " + CHECKPOINT + " was not found. Available checkpoints: " + ", ".join(models[:10])
    if LORA not in lora_list():
        return "ComfyUI is online, but portrait LoRA " + LORA + " was not found in models/loras."
    return "✓ ComfyUI connected. Checkpoint: " + CHECKPOINT + ". Portrait LoRA: " + LORA + " (0.60 / 0.65). Auto-art is " + ("on" if auto_enabled() else "off") + "."


def default_models(kind):
    return {"checkpoint": CHECKPOINT, "loras": [{"name": LORA, "model": 0.6, "clip": 0.65}]
            if LORA and kind == "npc" else [], "reference": None}


def workflow_kind(kind):
    return "npc" if kind in {"individual", "scene"} else "creature" if kind == "species" else "environment"


def configured_models(db, kind, key=None):
    return {**default_models(kind), **models.load(db, ("", kind)), **(models.load(db, key) if key else {})}

def safe_id(value):
    label = re.sub(r"[^a-z0-9_-]+", "-", value.lower()).strip("-")[:45] or "entity"
    return label + "-" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:10]

def select_entity(memory, campaign, name):
    name = name.strip().casefold()
    candidates = [e for e in memory.entities(campaign) if e["category"] in ("npc","location")]
    match = [e for e in candidates if name == e["name"].casefold()]
    if not match:
        match = [e for e in candidates if name in {a.casefold() for a in e["aliases"]}]
    if len(match) != 1:
        raise ValueError("No unique known NPC or location by that name. Use the exact name from your Obsidian notes.")
    return match[0]

def fact_text(facts, allowed, limit=1500):
    priority = {key:i for i,key in enumerate(IDENTITY_PRIORITY)}
    items = sorted(facts.items(), key=lambda item: priority.get(item[0],len(priority)))
    return ", ".join(k.replace("_"," ") + ": " + plain(v,350)
                     for k,v in items if k.lower().replace(" ","_") in allowed and v)[:limit]

def known_scene(memory,campaign,entity):
    """Use only the NPC's established location and public location facts."""
    if not entity:
        return ""
    facts=entity.get("facts",{})
    place=plain(facts.get("current_location") or facts.get("location"),200)
    if not place:
        connected=[c["name"] for c in entity.get("connections",[]) if c.get("kind")=="located_at" and c.get("category")=="location" and not c.get("incoming")]
        place=connected[0] if len(connected)==1 else ""
    if not place:
        return ""
    location=maybe_entity(memory,campaign,place)
    details=fact_text(location["facts"],LOCATION_VISUAL,700) if location and location["category"]=="location" else ""
    return ", ".join(v for v in (place,details) if v)

def entity_prompt(entity,scene="",extra=""):
    visual=fact_text(entity["facts"],VISUAL | profiles.VISUAL_KEYS,2000)
    if not visual and not extra:
        raise ValueError("No saved visual description yet. Ask Circe to describe this character or location first, then wait for memory to be indexed.")
    if entity["category"] == "location":
        return "score_9, score_8_up, score_7_up, fantasy RPG location, detailed environmental illustration, cinematic composition, " + visual
    # Known identity is first; extra details are restricted by the encounter classifier.
    return portrait_prompt(", ".join(v for v in (visual,extra) if v),scene)

def workflow(prompt, seed, prefix):
    def node(typ, **inputs):
        return {"class_type":typ,"inputs":inputs}
    portrait=getattr(prompt, "kind", None) in {"individual", "scene"} or PORTRAIT_STYLE in prompt
    negative = getattr(prompt, "negative", "")
    legacy_negative = PORTRAIT_NEGATIVE if portrait else ""
    if getattr(prompt, "nude", False):
        legacy_negative = legacy_negative.removesuffix(", nudity")
    if isinstance(prompt, profiles.RenderPrompt):
        legacy_negative = legacy_negative.replace(", photorealistic photograph", "")
    config = getattr(prompt, "model_config", None) or default_models("npc" if portrait else "environment")
    loras = config["loras"]
    source = str(7 + len(loras)) if loras else "1"
    graph={
        "1": node("CheckpointLoaderSimple",ckpt_name=config["checkpoint"]),
        "2": node("CLIPTextEncode",clip=[source,1],text=prompt),
        "3": node("CLIPTextEncode",clip=[source,1],text="score_4, score_5, score_6, low quality, blurry, bad anatomy, text, watermark" + legacy_negative + (", " + negative if negative else "")),
        "4": node("EmptyLatentImage",width=832 if portrait else 1024,height=1216 if portrait else 1024,batch_size=1),
        "5": node("KSampler",model=[source,0],positive=["2",0],negative=["3",0],latent_image=["4",0],seed=seed,steps=30,cfg=6,sampler_name="euler_ancestral",scheduler="normal",denoise=1.0),
        "6": node("VAEDecode",samples=["5",0],vae=["1",2]),
        "7": node("SaveImage",images=["6",0],filename_prefix=prefix)
    }
    previous = "1"
    for index, lora in enumerate(loras, 8):
        graph[str(index)] = node("LoraLoader", model=[previous, 0], clip=[previous, 1],
                                lora_name=lora["name"], strength_model=lora["model"], strength_clip=lora["clip"])
        previous = str(index)
    reference = config.get("reference")
    if reference:
        width, height = graph["4"]["inputs"]["width"], graph["4"]["inputs"]["height"]
        graph["20"] = node("LoadImage", image=reference["image"])
        graph["21"] = node("ImageScale", image=["20", 0], upscale_method="lanczos", width=width, height=height, crop="center")
        graph["4"] = node("VAEEncode", pixels=["21", 0], vae=["1", 2])
        graph["5"]["inputs"]["denoise"] = reference["denoise"]
    return graph

def render_image(prompt, seed, prefix):
    config = getattr(prompt, "model_config", None)
    if config:
        models.validate(api, config, checkpoint_list(), lora_list(), default_models("npc"))
    elif PORTRAIT_STYLE in prompt and LORA not in lora_list():
        raise ValueError("Missing portrait LoRA: " + LORA)
    priority = getattr(prompt, "priority", "gameplay")
    deadline = time.monotonic() + 60
    while True:
        models.GPU.wait(priority, timeout=max(0, deadline - time.monotonic()))
        queue = api("/queue")
        if not (queue.get("queue_running") or queue.get("queue_pending")):
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("ComfyUI already has queued work. Retry the render when its queue clears.")
        time.sleep(0.75)
    with models.GPU.submission(priority, timeout=max(0, deadline - time.monotonic())):
        result = api("/prompt", {"prompt":workflow(prompt,seed,prefix),"client_id":str(uuid.uuid4())})
    if not isinstance(result.get("prompt_id"),str):
        raise ValueError("ComfyUI did not accept the workflow: " + str(result)[:600])
    prompt_id = result["prompt_id"]
    end = time.monotonic() + 300
    while time.monotonic() < end:
        history = api("/history/" + quote(prompt_id,safe=""))
        job = history.get(prompt_id)
        if job:
            if job.get("status",{}).get("status_str") == "error":
                raise ValueError("ComfyUI render failed. Check its console for the error.")
            images = job.get("outputs",{}).get("7",{}).get("images",[])
            if images:
                image = images[0]
                params = urlencode({"filename":image["filename"],"subfolder":image.get("subfolder",""),"type":"output"})
                with urlopen(SERVER + "/view?" + params,timeout=20) as r:
                    data = r.read(MAX_IMAGE+1)
                if len(data)>MAX_IMAGE or not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data)<33:
                    raise ValueError("ComfyUI returned an invalid or oversized PNG.")
                return data
            if job.get("status",{}).get("completed"):
                raise ValueError("ComfyUI completed without a saved image.")
        time.sleep(1.5)
    raise TimeoutError("ComfyUI is still rendering. Check its queue; no portrait was attached.")


def probe_models(config):
    """Run a small real workflow when the installed file lacks model metadata."""
    queue = api("/queue")
    if queue.get("queue_running") or queue.get("queue_pending"):
        raise ValueError("ComfyUI is busy. Retry the model change when its queue clears.")
    prompt = profiles.RenderPrompt("clothed fantasy illustration, model compatibility check", "individual", "")
    prompt.model_config = {**config, "reference": None}
    graph = workflow(prompt, 1, "CirceCompatibility")
    graph["4"]["inputs"].update(width=256, height=256)
    graph["5"]["inputs"].update(steps=1)
    # Prefer the file-free node. PreviewImage is a temporary ComfyUI output.
    output = "SaveImageWebsocket" if api("/object_info/SaveImageWebsocket") else "PreviewImage"
    graph["7"] = {"class_type": output, "inputs": {"images": ["6", 0]}}
    with models.GPU.submission("gameplay", timeout=15):
        result = api("/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})
    prompt_id = result.get("prompt_id")
    if not isinstance(prompt_id, str):
        raise ValueError("ComfyUI did not accept the compatibility test.")
    end = time.monotonic() + 80
    while time.monotonic() < end:
        job = api("/history/" + quote(prompt_id, safe="")).get(prompt_id, {})
        status = job.get("status", {})
        if status.get("status_str") == "error":
            raise ValueError("ComfyUI could not render the selected workflow. The previous configuration is still active.")
        if status.get("completed"):
            return
        time.sleep(0.5)
    raise TimeoutError("The model compatibility test timed out. The previous configuration is still active.")

def within(root,path):
    if not path.resolve().is_relative_to(root.resolve()):
        raise OSError("Image destination is outside the intended folder.")
    return path

def save_new(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:
        f.write(data)

AUTO_SETTINGS = Path(__file__).with_name("circe-art-settings.json")
ART_ROOT = "Art Library"
ART_ROUTE = re.compile(r"^art/([a-z0-9_-]+)/([a-z0-9_-]+\.png)$")
ACTIVE_RENDERS = set()
RENDER_LOCK = threading.Lock()
GENERIC_SPECIES = set("goblin orc kobold wolf skeleton zombie spider dragon hobgoblin ogre troll ghoul bandit mouse fox".split()) | {"giant rat"}

def auto_enabled():
    try:
        return json.loads(AUTO_SETTINGS.read_text(encoding="utf-8")).get("auto", True) is not False
    except (OSError, ValueError, AttributeError):
        return True

def set_auto(enabled):
    temp = AUTO_SETTINGS.with_suffix(".tmp")
    temp.write_text(json.dumps({"auto":enabled}),encoding="utf-8")
    temp.replace(AUTO_SETTINGS)

def norm_name(value):
    return " ".join(str(value).casefold().strip().split())

def species_name(value):
    name = re.sub(r"^(?:(?:a|an|the|two|three|several|some|\d+)\s+)+", "", norm_name(value))
    aliases = {"goblins":"goblin","orcs":"orc","kobolds":"kobold","wolves":"wolf","skeletons":"skeleton",
               "zombies":"zombie","giant rats":"giant rat","spiders":"spider","dragons":"dragon",
               "hobgoblins":"hobgoblin","ogres":"ogre","trolls":"troll","ghouls":"ghoul","bandits":"bandit",
               "mice":"mouse","foxes":"fox"}
    name = re.sub(r"\s+#?\d+$", "", name)
    name = re.sub(r"\s+(?:scout|scouts|guard|guards|warrior|warriors|raider|raiders)$", "", name)
    if name in aliases:
        return aliases[name]
    head, separator, word = name.rpartition(" ")
    if word in aliases:
        word = aliases[word]
    elif len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "zes")):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return head + separator + word

def maybe_entity(memory,campaign,name):
    try:
        return select_entity(memory,campaign,name)
    except ValueError:
        return None

def art_paths(memory,campaign,kind,name):
    world = "species" if kind == "species" else safe_id(campaign)
    key = safe_id(kind + "-" + norm_name(name))
    route = f"art/{world}/{key}.png"
    artdir = memory.player / "Illustrations" / ART_ROOT / world
    image = within(memory.player,artdir/"Images"/(key+".png"))
    note = within(memory.player,artdir/(key+".md"))
    return route,image,note

def image_path(memory, route):
    match = ART_ROUTE.fullmatch(route)
    if not match:
        raise ValueError("Invalid art path")
    return within(memory.player,memory.player/"Illustrations"/ART_ROOT/match[1]/"Images"/match[2])

def current_art(memory,campaign,kind,name):
    route,image,note=art_paths(memory,campaign,kind,name)
    pointer=within(memory.player,note.with_suffix(".current.json"))
    if pointer.is_file():
        try:
            filename=json.loads(pointer.read_text(encoding="utf-8"))["filename"]
            if re.fullmatch(re.escape(image.stem)+r"-[a-f0-9]{12}\.png",filename):
                candidate=within(memory.player,image.with_name(filename))
                if candidate.is_file() and candidate.stat().st_size > 32:
                    return f"art/{route.split('/')[1]}/{filename}",candidate,note.with_name(candidate.stem+".md")
        except (OSError,ValueError,KeyError,TypeError):
            pass
    return route,image,note


def portrait_key(campaign, kind, name, entity):
    if kind == "species":
        return "", "species:" + species_name(name)
    if kind == "individual" and entity and entity["category"] == "npc":
        return campaign, f"npc-{entity['id']}"
    return None


def canonical_key(db, key):
    campaign, subject = key
    if not subject.startswith("npc-"):
        return key
    eid = int(subject[4:])
    if db.execute("SELECT 1 FROM entities WHERE campaign=? AND id=?", (campaign, eid)).fetchone():
        return key
    for row in db.execute("SELECT canonical_id,snapshot FROM merged_records WHERE campaign=? AND category='npc'", (campaign,)):
        if json.loads(row["snapshot"])["entity"]["id"] == eid:
            return campaign, f"npc-{row['canonical_id']}"
    return key


def valid_art(image):
    return image.is_file() and image.stat().st_size > 32


def artwork_for(memory, campaign, kind, name, entity=None, *, adopt=False):
    key = portrait_key(campaign, kind, name, entity)
    if key:
        with memory.connect() as db:
            key = canonical_key(db, key)
            row = db.execute("SELECT route FROM portrait_assets WHERE campaign=? AND subject=?", key).fetchone()
        if row and row["route"] and ART_ROUTE.fullmatch(row["route"]):
            route = row["route"]
            image = image_path(memory, route)
            if valid_art(image):
                return route, image, image.parent.parent / (image.stem + ".md")
    labels = ([key[1], entity["name"], *entity.get("aliases", [])] if key and kind == "individual"
              else [name, *(entity.get("aliases", []) if entity and kind == "location" else [])])
    if kind == "species":
        labels.extend([name + "s", name + "es"])
        if name.endswith("y"):
            labels.append(name[:-1] + "ies")
    for label in dict.fromkeys(labels):
        route, image, note = current_art(memory, campaign, kind, label)
        if valid_art(image):
            if key and adopt:
                store_artwork(memory, key, route)
            return route, image, note
    return None


def store_artwork(memory, key, route):
    with memory.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        target = canonical_key(db, key)
        if target != key:
            row = db.execute("SELECT route FROM portrait_assets WHERE campaign=? AND subject=?", target).fetchone()
            if row and row["route"] and valid_art(image_path(memory, row["route"])):
                return row["route"]
        db.execute("""
            INSERT INTO portrait_assets(campaign,subject,route) VALUES(?,?,?)
            ON CONFLICT(campaign,subject) DO UPDATE SET route=excluded.route
        """, (*target, route))
        return route


def claim_automatic_art(memory, key):
    with memory.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        return db.execute("""
            INSERT INTO portrait_assets(campaign,subject,attempted) VALUES(?,?,1)
            ON CONFLICT(campaign,subject) DO UPDATE SET attempted=1
            WHERE portrait_assets.attempted=0
        """, canonical_key(db, key)).rowcount == 1

def entity_art_links(memory,campaign,entity):
    kind="individual" if entity["category"]=="npc" else "location"
    existing = artwork_for(memory, campaign, kind, entity["name"], entity)
    if not existing:
        return None
    _,image,note=existing
    entity_rel=f"{CATEGORIES[entity['category']]}/{safe_name(campaign)}/{safe_name(entity['name'])}"
    backlink=f"[[{memory.link_prefix+entity_rel}|{safe_name(entity['name'])}]]"
    if note.is_file():
        text=note.read_text(encoding="utf-8")
        if generated(text) and backlink not in text:
            lines=text.splitlines()
            links=[i for i,line in enumerate(lines) if line.startswith("[[") and line.endswith("]]")]
            if links:
                lines[links[0]]=backlink
            else:
                title=next((i for i,line in enumerate(lines) if line.startswith("# ")),None)
                if title is not None:
                    lines[title+1:title+1]=["",backlink]
            atomic_write(note,"\n".join(lines)+"\n")
    return (memory.link_prefix+image.relative_to(memory.player).as_posix(),
            memory.link_prefix+note.relative_to(memory.player).with_suffix("").as_posix())

def refresh_character_note(memory,campaign):
    # Export is also called after asynchronous indexing, so an early portrait
    # will be linked when the character name is established.
    if hasattr(memory,"export"):
        try:
            memory.export(campaign, force_art=True)
        except (OSError,ValueError,sqlite3.Error) as error:
            print("Portrait note refresh deferred:",error,flush=True)

def cached_art(memory,campaign,kind,name,prompt,entity=None,force=False,*,on_rendering=None, defaults=None, edit=""):
    key = portrait_key(campaign, kind, name, entity)
    active_key = (str(memory.db), *(key or (campaign, kind, name)))
    with RENDER_LOCK:
        if active_key in ACTIVE_RENDERS:
            raise ValueError(f"An illustration of {name} is already rendering.")
        ACTIVE_RENDERS.add(active_key)
    try:
        return save_artwork(memory, campaign, kind, name, prompt, entity, force, on_rendering, key, defaults, edit)
    finally:
        with RENDER_LOCK:
            ACTIVE_RENDERS.remove(active_key)


def recover_visual_identity(memory, db, campaign, entity, identity, existing):
    labels = [entity["name"], *entity.get("aliases", [])][:12]
    search = " OR ".join("instr(lower(gm),lower(?))>0" for _ in labels)
    recovered = {}
    for row in db.execute(f"""
        SELECT gm FROM turns WHERE campaign=? AND ({search}) ORDER BY id DESC LIMIT 30
    """, (campaign, *labels)):
        for field, value in profiles.transcript_details(row["gm"], labels).items():
            recovered.setdefault(field, value)
    routes = {
        row["route"]: row["prompt"] for row in db.execute("""
            SELECT route,prompt FROM portrait_versions WHERE campaign=? AND subject=? ORDER BY rowid LIMIT 20
        """, identity)
    }
    if existing:
        routes.setdefault(existing[0], "")
    for label in dict.fromkeys((identity[1], *labels)):
        route, image, _ = art_paths(memory, campaign, "individual", label)
        for candidate in sorted(image.parent.glob(image.stem + "*.png"))[:20]:
            if re.fullmatch(re.escape(image.stem) + r"(?:-[a-f0-9]{12})?\.png", candidate.name):
                routes.setdefault(route.rsplit("/", 1)[0] + "/" + candidate.name, "")
    for route, prompt in routes.items():
        if not prompt and ART_ROUTE.fullmatch(route):
            image = image_path(memory, route)
            note = within(memory.player, image.parent.parent / (image.stem + ".md"))
            try:
                body = note.read_text(encoding="utf-8") if note.stat().st_size <= 16000 else ""
            except (OSError, UnicodeError):
                body = ""
            if generated(body) and "Type: individual" in body:
                prompt = body.partition("**Prompt:** ")[2].strip()
        description = prompt.removeprefix(PORTRAIT_QUALITY)
        if description.startswith((PORTRAIT_STYLE, OLD_PORTRAIT_STYLE)):
            style = PORTRAIT_STYLE if description.startswith(PORTRAIT_STYLE) else OLD_PORTRAIT_STYLE
            description = description.removeprefix(style).lstrip(", ")
        elif "fantasy character portrait, waist-up composition, " in description:
            description = description.partition("fantasy character portrait, waist-up composition, ")[2]
        else:
            continue
        for field, value in profiles.visible_details(description.split(", setting: ", 1)[0]).items():
            recovered.setdefault(field, value)
    # Do not let a recovered ancestry compete with a stored race/species field.
    if any(entity["facts"].get(field) for field in ("ancestry", "race", "species")):
        recovered.pop("ancestry", None)
    return recovered


def save_artwork(memory, campaign, kind, name, prompt, entity, force, on_rendering, key, defaults, edit):
    existing = artwork_for(memory, campaign, kind, name, entity, adopt=True)
    if existing and not force:
        return existing[0], True
    facts = entity["facts"] if entity else {}
    with memory.connect() as db:
        npc = kind in {"individual", "scene"}
        npc_key = portrait_key(campaign, "individual", name, entity) if npc else key
        identity = canonical_key(db, npc_key) if npc_key else (campaign, kind + ":" + name)
        recovered = recover_visual_identity(memory, db, campaign, entity, identity, existing) if npc and npc_key else {}
        visual, preferences, adult = profiles.visual_profile(db, identity, facts, defaults, recovered)
        kind_name = workflow_kind(kind)
        model_config = configured_models(db, kind_name, identity if npc_key and npc else None)
        priority = models.load(db, ("", "scheduler")).get("priority", "gameplay")
        if isinstance(defaults, dict) and defaults.get("useWorldStrengths") is True and not (
            npc and npc_key and "loras" in models.load(db, identity)
        ):
            model_config["loras"] = [
                {**entry, "model": models.strength(defaults.get("modelStrength", entry["model"])),
                 "clip": models.strength(defaults.get("clipStrength", entry["clip"]))}
                for entry in model_config["loras"]
            ]
        locked = profiles.get_profile(db, identity)[3]
        if key and existing:
            db.execute("INSERT OR IGNORE INTO portrait_versions(campaign,subject,route) VALUES(?,?,?)",
                       (*identity, existing[0]))
        used_seeds = {row["seed"] for row in db.execute(
            "SELECT seed FROM portrait_versions WHERE campaign=? AND subject=? AND seed IS NOT NULL", identity
        )} if key else set()
    if kind in {"individual", "scene"}:
        scene = prompt.rpartition(", setting: ")[2] if ", setting: " in prompt else ""
        # A first-encounter classifier can supply visible detail. Regeneration
        # must use the identity's stored profile or its named evidence.
        if not force and not profiles.has_identity(visual) and on_rendering and prompt.startswith(PORTRAIT_QUALITY + PORTRAIT_STYLE):
            description = prompt.removeprefix(PORTRAIT_QUALITY + PORTRAIT_STYLE).split(", setting: ", 1)[0]
            visual = {**profiles.visible_details(description), **visual}
        if not profiles.has_identity(visual):
            raise ValueError(f"No supported appearance for {name}. Add an appearance override with (portrait profile {name} | …) or index a clear description before rendering")
        safe_visual = {k: v for k, v in visual.items() if not profiles.RESTRICTED.search(str(v))}
        if adult and preferences["coverage"] == "artistic adult nudity" and preferences["pose"] != "suggestive":
            safe_visual = {k: v for k, v in safe_visual.items() if k not in {"clothing", "outfit", "armor"}}
        visual_text = fact_text(safe_visual, profiles.VISUAL_KEYS, 2000)
        if not (adult and preferences["coverage"] == "artistic adult nudity" and preferences["pose"] != "suggestive"):
            visual_text = ", ".join(filter(None, (visual_text, profiles.inferred_outfit(safe_visual))))
        base = f"score_9, score_8_up, score_7_up, fantasy character portrait, waist-up composition, {name}, {visual_text}"
        if scene and not profiles.RESTRICTED.search(scene):
            base += ", setting: " + scene
    else:
        base = prompt if not profiles.RESTRICTED.search(prompt) else (
            "fantasy RPG creature illustration" if kind == "species" else "fantasy RPG environment illustration"
        )
    prompt = profiles.styled_prompt(kind, base, preferences, adult, edit=edit)
    prompt.model_config = model_config
    prompt.priority = priority
    file_key = key[1] if key and kind == "individual" else name
    base_route,base_image,base_note=art_paths(memory,campaign,kind,file_key)
    pointer=None
    if force or base_image.exists():
        # Keep previous images so old Foundry chat messages still show their original art.
        suffix=uuid.uuid4().hex[:12]
        image=within(memory.player,base_image.with_name(base_image.stem+"-"+suffix+".png"))
        note=within(memory.player,base_note.with_name(image.stem+".md"))
        route=f"art/{base_route.split('/')[1]}/{image.name}"
        pointer=within(memory.player,base_note.with_suffix(".current.json"))
    else:
        route,image,note=base_route,base_image,base_note
    seed=secrets.randbelow(2**53)
    while seed in used_seeds:
        seed=secrets.randbelow(2**53)
    print(f"Rendering {name} using {model_config['checkpoint']}...",flush=True)
    if on_rendering:
        on_rendering(name)
    prefix = "Circe/" + safe_id(file_key)
    created = datetime.now().astimezone().isoformat(timespec="seconds")
    generation = generation_metadata.snapshot(workflow(prompt, seed, prefix), created)
    data=render_image(prompt,seed,prefix)
    image.parent.mkdir(parents=True,exist_ok=True)
    temp=image.with_suffix(".tmp")
    temp.write_bytes(data)
    temp.replace(image)
    rel=image.relative_to(memory.player).as_posix()
    content=metadata("illustration")+f"# {md(name)} — illustration\n\n"
    if entity:
        category=CATEGORIES[entity["category"]]
        entity_rel=f"{category}/{safe_name(campaign)}/{safe_name(entity['name'])}"
        content+=f"[[{memory.link_prefix+entity_rel}|{safe_name(entity['name'])}]]\n\n"
    content+=f"![[{memory.link_prefix+rel}]]\n\n"
    for item in model_config["loras"]:
        content += f"LoRA: {md(item['name'])} ({item['model']} / {item['clip']})\n\n"
    content+=f"Type: {kind}\n\nGenerated: {created}\n\nCheckpoint: {md(model_config['checkpoint'])}\n\nSeed: {seed}\n\n**Prompt:** {md(prompt)}\n"
    atomic_write(note,content)
    if pointer and (not key or not locked):
        pointer_temp=pointer.with_suffix(".tmp")
        pointer_temp.write_text(json.dumps({"filename":image.name}),encoding="utf-8")
        pointer_temp.replace(pointer)
    selected_route = route
    if key:
        with memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            identity = canonical_key(db, key)
            db.execute("""
                INSERT OR IGNORE INTO portrait_versions(campaign,subject,route,seed,prompt,negative,generation)
                VALUES(?,?,?,?,?,?,?)
            """, (*identity, route, seed, str(prompt), prompt.negative, json.dumps(generation, ensure_ascii=False)))
            if not profiles.get_profile(db, identity)[3]:
                preferred = db.execute("SELECT route FROM portrait_assets WHERE campaign=? AND subject=?", identity).fetchone()
                if identity != key and preferred and preferred["route"] and valid_art(image_path(memory, preferred["route"])):
                    selected_route = preferred["route"]
                else:
                    db.execute("""
                        INSERT INTO portrait_assets(campaign,subject,route) VALUES(?,?,?)
                        ON CONFLICT(campaign,subject) DO UPDATE SET route=excluded.route
                    """, (*identity, route))
    print("Illustration saved:",note,flush=True)
    if kind in ("individual","location"):
        refresh_character_note(memory,campaign)
    return selected_route, selected_route != route

SCHEMA={"type":"object","properties":{
    "kind":{"type":"string","enum":["none","species","individual"]},
    "name":{"type":"string"},
    "species":{"type":"string"},
    "appearance":{"type":"string"},
    "scene":{"type":"string"}
},"required":["kind","name","species","appearance","scene"]}

AUTO_PROMPT="""Identify at most ONE newly encountered visible creature or person from the latest player action and GM narration. The previous exchanges are context only. Return none for ongoing conversation with the same already encountered person, repeated attack rounds, background crowds, distant rumors, a hypothetical or a name merely mentioned. A newly appeared generic foe or group (such as goblins or wolves) is species: output its generic SINGULAR creature type, not a place, number, adjective, title or name; appearance should be empty. A new named or distinctive person the player directly meets, speaks to or singles out is individual. If the player specifically talks directly with a previously generic goblin, use individual, with a stable identifying label such as an established name or a distinctive label from narration. Do not turn every anonymous enemy attacked in combat into an individual. Keep a known NPC's canonical name whenever possible. For individual, species is the explicitly established ancestry; never guess human. Appearance includes only visible, nonsexual details established in the exchange or recent scene, especially complexion, species-specific anatomy, hair, eyes, build, clothing. Do not contradict known NPC facts; include new details only if consistent. Scene is a short visible setting description from the latest exchange or immediately preceding scene: named place, region, architecture, time, weather, lighting and surroundings only when established. No guessed canon or secrets; empty if unknown, and empty for species or none. If no new relevant encounter, return none. Never use out-of-character discussion as an encounter."""

ENCOUNTER_CUE = re.compile(
    r"\b(?:appear\w*|emerg\w*|approach\w*|arriv\w*|introduc\w*|step(?:s|ped)? (?:out|forward|into)|"
    r"encounter\w*|spot\w*|come into view|comes into view|you (?:see|notice|meet)|leap\w*|rush\w*|"
    r"pad(?:s|ded)? into|prowl\w*|round(?:s|ed)? the corner|bar(?:s|red)? (?:your|the) way|standing (?:before|ahead)|"
    r"block(?:s|ed)? (?:your|the) (?:path|way))\b", re.I
)
NO_ART = {"action": "reply", "text": "", "setting": True}


def species_mentioned(species, text):
    if re.search(label_pattern(species), text, re.I):
        return True
    words = re.findall(r"[^\W_]+", text.casefold())
    width = len(species.split())
    return any(species_name(" ".join(words[pos:pos+width])) == species for pos in range(len(words))) or bool(
        re.search(label_pattern(species + "s"), text, re.I)
    )


def choose_automatic_art(memory, campaign, turn_id, player, reply, history, classifier):
    if not auto_enabled() or not memory:
        return None
    end = time.monotonic() + 100
    candidates = memory.portrait_candidates(campaign, turn_id)
    while candidates is None and auto_enabled() and time.monotonic() < end:
        time.sleep(0.5)
        candidates = memory.portrait_candidates(campaign, turn_id)
    if candidates is None or not auto_enabled():
        return None
    if not candidates and not ENCOUNTER_CUE.search(reply):
        return None
    recent_encounters = [turn["gm"] for turn in history[-3:] if ENCOUNTER_CUE.search(turn["gm"])]
    available = [
        entity for entity in candidates
        if not artwork_for(memory, campaign, "individual", entity["name"], entity, adopt=True)
    ]
    if candidates and not available:
        return None
    known=[{"name":e["name"],"aliases":e["aliases"],"species":e["facts"].get("species",e["facts"].get("ancestry","")),"appearance":fact_text(e["facts"],VISUAL,600)} for e in available]
    data=json.dumps({"latest_player":player,"latest_gm":reply,"recent":history[-2:],"known_npcs":known},ensure_ascii=False)
    decision=json.loads(classifier("qwen3:8b",AUTO_PROMPT,data,timeout=50,think=False,format=SCHEMA,options={"temperature":0,"num_predict":480}))
    kind=decision.get("kind")
    if kind not in ("species","individual"):
        return None
    if kind=="species":
        name=species_name(plain(decision.get("species") or decision.get("name"),80))
        if (not name or not ENCOUNTER_CUE.search(reply) or not species_mentioned(name, reply)
                or any(species_mentioned(name, scene) for scene in recent_encounters)):
            return None
        entity=None
        prompt="score_9, score_8_up, score_7_up, fantasy RPG creature illustration, full body " + name + ", neutral pose, detailed fantasy art, plain background"
    else:
        name=plain(decision.get("name"),100)
        if not name:
            return None
        matches = [e for e in available if norm_name(name) in {norm_name(e["name"]), *(norm_name(a) for a in e["aliases"])}]
        if len(matches) != 1:
            return None
        entity = matches[0]
        scene=plain(decision.get("scene"),700) or known_scene(memory,campaign,entity)
        appearance=plain(decision.get("appearance"),850)
        ancestry=plain(decision.get("species"),80)
        name=entity["name"]
        established_species = entity["facts"].get("species") or entity["facts"].get("ancestry") or ancestry
        if not established_species and species_name(name) in GENERIC_SPECIES:
            established_species = species_name(name)
        if established_species and species_name(name) == species_name(established_species):
            # A label such as Goblin Scout is a species encounter until a distinct identity is established.
            name, kind, entity = species_name(established_species), "species", None
            if (not ENCOUNTER_CUE.search(reply) or not species_mentioned(name, reply)
                    or any(species_mentioned(name, scene) for scene in recent_encounters)):
                return None
            prompt = "score_9, score_8_up, score_7_up, fantasy RPG creature illustration, full body " + name + ", neutral pose"
        else:
            if any(entity["facts"].get(k) for k in ("ancestry","species","race")):
                ancestry=""
            extra = ", ".join(v for v in (ancestry, appearance) if v)
            prompt = (entity_prompt(entity, scene=scene, extra=extra)
                      if extra or fact_text(entity["facts"], VISUAL) else portrait_prompt("fantasy person", scene))
    return kind, name, entity, prompt


def auto_art(memory,campaign,turn_id,player,reply,history,classifier,*,on_rendering=None,slot=None,defaults=None):
    choice = choose_automatic_art(memory, campaign, turn_id, player, reply, history, classifier)
    if not choice:
        return NO_ART
    kind, name, entity, prompt = choice
    if slot and not slot.acquire(timeout=25):
        raise TimeoutError("Automatic portrait queue is busy.")
    try:
        key = portrait_key(campaign, kind, name, entity)
        if (not auto_enabled() or artwork_for(memory, campaign, kind, name, entity, adopt=True)
                or not claim_automatic_art(memory, key)):
            return NO_ART
        route,reused=cached_art(memory,campaign,kind,name,prompt,entity,on_rendering=on_rendering,defaults=defaults)
        if reused or not auto_enabled():
            return NO_ART
        return {"action":"reply","text":name,"image":route,"setting":True}
    finally:
        if slot:
            slot.release()


class AutomaticArtwork:
    """Bounded, process-local delivery. SQLite owns portrait identity and attempts."""
    def __init__(self):
        self.lock = threading.Lock()
        self.slot = models.RenderSlot()
        self.jobs = {}

    def submit(self, memory, campaign, turn_id, player, reply, history, classifier, defaults=None):
        return self.enqueue(campaign, lambda rendering: auto_art(
            memory, campaign, turn_id, player, reply, history, classifier,
            on_rendering=rendering, slot=self.slot, defaults=defaults))

    def submit_manual(self, memory, campaign, text, defaults):
        def render(rendering):
            if not self.slot.acquire(timeout=25, preferred=True):
                raise TimeoutError("Artwork queue is busy. Retry the render command.")
            try:
                result = command(memory, campaign, text, defaults=defaults, on_rendering=rendering)
                return result if result.get("image") else {"art_error": result["text"]}
            finally:
                self.slot.release()
        return self.enqueue(campaign, render)

    def enqueue(self, campaign, task):
        now = time.monotonic()
        with self.lock:
            self.jobs = {key: job for key, job in self.jobs.items() if now - job["created"] < 480}
            if sum(job["state"] in {"pending", "rendering"} for job in self.jobs.values()) >= 8:
                return None
            if len(self.jobs) >= 64:
                oldest = next(key for key, job in self.jobs.items() if job["state"] not in {"pending", "rendering"})
                del self.jobs[oldest]
            job_id = uuid.uuid4().hex
            self.jobs[job_id] = {"campaign": campaign, "created": now, "state": "pending"}
        worker = threading.Thread(target=self.run, name="circe-auto-art", daemon=True,
                                  args=(job_id, task))
        worker.start()
        return job_id

    def run(self, job_id, task):
        def rendering(name):
            with self.lock:
                if job_id in self.jobs:
                    self.jobs[job_id].update(state="rendering", name=name)
        try:
            result = task(rendering)
            state = "ready" if result.get("image") else "failed" if result.get("art_error") else "skipped"
        except Exception as error:
            print("Automatic illustration skipped:", error, flush=True)
            state = "failed"
            result = {"art_error": "Automatic portrait could not finish. Use (render NAME) to retry."}
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id].update(state=state, result=result)

    def poll(self, campaign, job_id):
        if not isinstance(job_id, str):
            return None
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job["campaign"] != campaign:
                return None
            state = job["state"]
            if state in {"pending", "rendering"}:
                return {"art_state": state, "portrait_name": job.get("name")}
            self.jobs.pop(job_id)
            return {"art_state": state, "portrait_name": job.get("name"), **job["result"]}

    def summary(self):
        with self.lock:
            return {state: sum(job["state"] == state for job in self.jobs.values())
                    for state in ("pending", "rendering", "ready", "failed")}


MODEL_COMMAND = re.compile(
    r"\(\s*(list loras|list checkpoints|load lora|unload lora|load checkpoint|artwork status|"
    r"artwork priority|artwork reference)(?:\s+([^\n]*?))?\s*\)", re.I
)


def model_scope(memory, campaign, label):
    label = label.strip()
    if not label or label.casefold() in models.KINDS:
        kind = label.casefold() or "npc"
        return kind, ("", kind)
    if label.casefold().startswith("npc:"):
        entity = select_entity(memory, campaign, label[4:].strip())
        if entity["category"] == "npc":
            return "npc", portrait_key(campaign, "individual", entity["name"], entity)
    raise ValueError("Use npc, creature, environment, or npc:NAME as the artwork scope.")


def model_command(memory, campaign, match, queue=None):
    operation = match[1].casefold()
    args = [value.strip() for value in (match[2] or "").split("|")]
    if operation in {"list loras", "list checkpoints"}:
        inventory = lora_list() if operation == "list loras" else checkpoint_list()
        return "\n".join(sorted(inventory, key=str.casefold)) or "No installed models found."
    if memory is None:
        raise ValueError("Campaign memory is unavailable.")
    if operation == "artwork priority":
        priority = args[0].casefold()
        if len(args) != 1 or priority not in models.PRIORITIES:
            raise ValueError("Choose gameplay, balanced, or artwork.")
        with memory.connect() as db:
            models.save(db, ("", "scheduler"), {"priority": priority})
        return f"Artwork priority set to {priority}."
    if operation == "artwork status":
        with memory.connect() as db:
            priority = models.load(db, ("", "scheduler")).get("priority", "gameplay")
            scopes = [model_scope(memory, campaign, args[0])] if args[0] else [(k, ("", k)) for k in sorted(models.KINDS)]
            configs = [f"{scope[1]}: " + json.dumps(configured_models(db, kind, scope), ensure_ascii=False)
                       for kind, scope in scopes]
        try:
            remote = api("/queue")
            service = f"{len(remote.get('queue_running', []))} running, {len(remote.get('queue_pending', []))} queued"
        except (OSError, ValueError):
            service = "unavailable"
        return "\n".join([f"Priority: {priority}", *configs,
                          f"Bridge jobs: {json.dumps(queue or {})}",
                          f"ComfyUI: {service}"])
    size = {"load lora": 4, "unload lora": 2, "load checkpoint": 2, "artwork reference": 3}[operation]
    if len(args) > size:
        raise ValueError("Too many artwork command arguments.")
    args += [""] * (size - len(args))
    kind, scope = model_scope(memory, campaign, args[-1])
    with memory.connect() as db:
        local = models.load(db, scope)
        config = configured_models(db, kind, scope)
    if operation == "load checkpoint":
        change = {"checkpoint": models.match_model(args[0], checkpoint_list())}
    elif operation == "load lora":
        name = models.match_model(args[0], lora_list())
        model = models.strength(args[1] or "0.6")
        clip = models.strength(args[2] or args[1] or "0.65")
        entry = {"name": name, "model": model, "clip": clip}
        stack = [entry if item["name"] == name else item for item in config["loras"]]
        if not any(item["name"] == name for item in stack):
            stack.append(entry)
        if len(stack) > 4:
            raise ValueError("Use at most four LoRAs in a workflow.")
        change = {"loras": stack}
    elif operation == "unload lora":
        if args[0].casefold() == "all":
            change = {"loras": []}
        else:
            name = models.match_model(args[0], [item["name"] for item in config["loras"]])
            change = {"loras": [item for item in config["loras"] if item["name"] != name]}
    else:
        if args[0].casefold() == "off":
            change = {"reference": None}
        else:
            denoise = models.strength(args[1] or "0.60")
            if not 0.3 <= denoise <= 0.95:
                raise ValueError("Reference denoise must be between 0.3 and 0.95.")
            image = args[0]
            if not image or any(part in {"", ".", ".."} for part in image.replace("\\", "/").split("/")):
                raise ValueError("Use an existing relative ComfyUI input image name.")
            change = {"reference": {"image": image, "denoise": denoise}}
    checkpoint_inventory, lora_inventory = checkpoint_list(), lora_list()
    updated = {**config, **change}
    needs_probe = models.validate(api, updated, checkpoint_inventory, lora_inventory, default_models("npc"))
    verified = set()
    if needs_probe:
        probe_models(updated)
        verified.add(json.dumps(updated, sort_keys=True))
    if scope == ("", "npc"):
        with memory.connect() as db:
            overrides = db.execute("SELECT subject,settings FROM artwork_models WHERE subject LIKE 'npc-%'").fetchall()
        for override in overrides:
            try:
                effective = {**updated, **json.loads(override["settings"])}
                fingerprint = json.dumps(effective, sort_keys=True)
                if fingerprint not in verified and models.validate(
                    api, effective, checkpoint_inventory, lora_inventory, default_models("npc")
                ):
                    probe_models(effective)
                    verified.add(fingerprint)
            except ValueError as error:
                raise ValueError(f"{override['subject']} would become incompatible: {error}") from error
    with memory.connect() as db:
        models.save(db, scope, {**local, **change})
    note = "\nModel metadata was unavailable for part of the stack. The ComfyUI render probe passed." if verified else ""
    return f"Updated {scope[1]} artwork: " + json.dumps(change, ensure_ascii=False) + note


def version_generation(memory, row):
    if row["generation"]:
        try:
            snapshot = json.loads(row["generation"])
            if isinstance(snapshot, dict):
                return snapshot
        except ValueError:
            pass
    recovered = {}
    if ART_ROUTE.fullmatch(row["route"]):
        image = image_path(memory, row["route"])
        note = within(memory.player, image.parent.parent / (image.stem + ".md"))
        try:
            body = note.read_text(encoding="utf-8") if note.stat().st_size <= 32000 else ""
        except (OSError, UnicodeError):
            body = ""
        if generated(body):
            recovered = generation_metadata.legacy_note(body)
        try:
            recovered.update(generation_metadata.legacy_png(image))
        except (OSError, ValueError):
            pass
    if row["seed"] is not None:
        recovered.setdefault("seed", row["seed"])
    if row["prompt"]:
        recovered.setdefault("positive", row["prompt"])
    if row["negative"] and "negative" not in recovered:
        recovered["negative_guidance"] = row["negative"]
    return recovered


def version_status(row, current, locked):
    if row["route"] != current:
        return "saved"
    return "current, locked" if locked else "current, unlocked"


def portrait_management(memory, campaign, operation, details):
    if not memory:
        raise ValueError("Campaign memory is unavailable.")
    name, separator, extra = details.partition("|")
    entity = select_entity(memory, campaign, name.strip())
    if entity["category"] != "npc":
        raise ValueError("Portrait management requires a known NPC.")
    key = portrait_key(campaign, "individual", name, entity)
    if operation == "profile":
        with memory.connect() as db:
            facts, appearance, preferences, _ = profiles.get_profile(db, key)
            if separator:
                payload = json.loads(extra)
                if not isinstance(payload, dict) or set(payload) - {"appearance", "settings"}:
                    raise ValueError("Supply a JSON object with appearance or settings.")
                appearance = profiles.appearance(payload["appearance"]) if "appearance" in payload else appearance
                preferences = profiles.settings(payload["settings"], strict=True) if "settings" in payload else preferences
                profiles.profile_settings(db, key, preferences, appearance)
            visual = {k: v for k, v in {**facts, **entity["facts"]}.items() if k in profiles.VISUAL_KEYS}
            return {"text": f"{entity['name']} portrait profile\n" + json.dumps(
                {"established": visual, "appearance": appearance, "settings": preferences}, ensure_ascii=False)}
    existing = artwork_for(memory, campaign, "individual", entity["name"], entity, adopt=True)
    with memory.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        for label in dict.fromkeys((key[1], entity["name"], *entity["aliases"])):
            route, image, _ = art_paths(memory, campaign, "individual", label)
            for candidate in sorted(image.parent.glob(image.stem + "*.png")):
                if re.fullmatch(re.escape(image.stem) + r"(?:-[a-f0-9]{12})?\.png", candidate.name) and valid_art(candidate):
                    db.execute("INSERT OR IGNORE INTO portrait_versions(campaign,subject,route) VALUES(?,?,?)",
                               (*key, route.rsplit("/", 1)[0] + "/" + candidate.name))
        if existing:
            db.execute("INSERT OR IGNORE INTO portrait_versions(campaign,subject,route) VALUES(?,?,?)", (*key, existing[0]))
        if operation in {"lock", "unlock"}:
            if operation == "lock" and not existing:
                raise ValueError("Generate or select a portrait before locking it.")
            db.execute("""
                INSERT INTO portrait_profiles(campaign,subject,locked) VALUES(?,?,?)
                ON CONFLICT(campaign,subject) DO UPDATE SET locked=excluded.locked
            """, (*key, int(operation == "lock")))
            return {"text": f"{entity['name']} portrait {operation}ed."}
        versions = db.execute("""
            SELECT rowid AS id,route,seed,prompt,negative,generation FROM portrait_versions
            WHERE campaign=? AND subject=? ORDER BY rowid
        """, key).fetchall()
        current = existing[0] if existing else ""
        locked = profiles.get_profile(db, key)[3]
        if operation == "details":
            selected = next((row for row in versions if str(row["id"]) == extra.strip()), None)
            if not selected:
                raise ValueError("Use (portrait details NAME | VERSION) with an ID from (portrait versions NAME).")
            data = version_generation(memory, selected)
            show = generation_metadata.display
            labels = (("Checkpoint", "checkpoint"), ("Seed", "seed"), ("Sampler", "sampler"),
                      ("Scheduler", "scheduler"), ("Steps", "steps"), ("CFG", "cfg"), ("Resolution", "resolution"),
                      ("Denoise", "denoise"), ("Generated", "generated_at"))
            lines = [f"{entity['name']} portrait {selected['id']} ({version_status(selected, current, locked)})"]
            lines.extend(f"{label}: {show(data.get(field))}" for label, field in labels)
            lines += [
                f"LoRAs: {generation_metadata.display_loras(data.get('loras'))}",
                f"Reference image: {show(data.get('reference', 'unknown') or 'none')}",
                f"Positive prompt\n{show(data.get('positive'))}",
                f"Negative prompt\n{show(data.get('negative'))}",
            ]
            if data.get("negative_guidance"):
                lines.append(f"Recorded negative guidance (partial)\n{data['negative_guidance']}")
            return {"text": "\n".join(lines)}
        if operation == "prompt":
            selected = next((row for row in versions if (
                str(row["id"]) == extra.strip() if separator else existing and row["route"] == existing[0]
            )), None)
            if not selected or not selected["prompt"]:
                raise ValueError("No stored prompt for this version.")
            return {"text": "Positive prompt\n" + selected["prompt"] + "\nNegative prompt\n" + selected["negative"]}
        if operation == "restore":
            selected = next((row for row in versions if str(row["id"]) == extra.strip()), None)
            if not selected or not valid_art(image_path(memory, selected["route"])):
                raise ValueError("Choose an available version ID from (portrait versions NAME).")
            db.execute("""
                INSERT INTO portrait_assets(campaign,subject,route) VALUES(?,?,?)
                ON CONFLICT(campaign,subject) DO UPDATE SET route=excluded.route
            """, (*key, selected["route"]))
            result = {"text": f"Restored {entity['name']} portrait version {selected['id']}.", "image": selected["route"]}
        else:
            lines = [f"{entity['name']} portrait versions" + (" (locked)" if locked else "")]
            for row in versions:
                data = version_generation(memory, row)
                lines.append(f"{row['id']} ({version_status(row, current, locked)}) | "
                             f"Checkpoint: {generation_metadata.display(data.get('checkpoint'))} | "
                             f"LoRAs: {generation_metadata.display_loras(data.get('loras'))} | "
                             f"Seed: {generation_metadata.display(data.get('seed'))}")
            return {"text": "\n".join(lines) if versions else "No saved portrait versions."}
    refresh_character_note(memory, campaign)
    return result


def command(memory,campaign,text,*,defaults=None,on_rendering=None,queue=None):
    config = MODEL_COMMAND.fullmatch(text)
    if config:
        try:
            message = model_command(memory, campaign, config, queue)
        except (ValueError, KeyError, OSError, sqlite3.Error) as error:
            message = str(error)
        return {"action": "reply", "text": message, "setting": True}
    switch=re.fullmatch(r"\(\s*auto\s+art\s+(on|off|status)\s*\)",text,re.I)
    if switch:
        value=switch[1].lower()
        if value != "status":
            set_auto(value=="on")
        return {"action":"reply","text":"✓ Automatic illustrations "+("enabled." if auto_enabled() else "disabled."),"setting":True}
    management = re.fullmatch(r"\(\s*portrait\s+(profile|versions|details|prompt|restore|lock|unlock)\s+(.+?)\s*\)", text, re.I)
    if management:
        try:
            result = portrait_management(memory, campaign, management[1].lower(), management[2])
            return {"action": "reply", "setting": True, **result}
        except (ValueError, OSError, sqlite3.Error) as error:
            return {"action": "reply", "setting": True, "text": str(error)}
    match=re.fullmatch(r"\(\s*render\s+(.+?)\s*\)",text,re.I)
    if not match:
        return None
    try:
        name, _, edit = match.group(1).partition("|")
        name, edit = name.strip(), edit.strip()
        force=bool(edit)
        if name.casefold().startswith("again "):
            name=name[6:].strip()
            force=True
        elif name.casefold().endswith(" again"):
            name=name[:-6].strip()
            force=True
        if name.casefold()=="status":
            return {"action":"reply","text":status(),"setting":True}
        if memory is None:
            raise ValueError("Campaign memory is unavailable.")
        if name.casefold().startswith("species "):
            name=species_name(name[8:])
            if not name:
                raise ValueError("Name a creature species.")
            entity=None
            kind="species"
            prompt="score_9, score_8_up, score_7_up, fantasy RPG creature illustration, full body "+name+", neutral pose, detailed fantasy art, plain background"
        else:
            entity=maybe_entity(memory,campaign,name)
            scene=""
            if not entity:
                contextual=re.fullmatch(r"(.+?)\s+(?:in|at)\s+(.+)",name,re.I)
                if contextual:
                    candidate=maybe_entity(memory,campaign,contextual[1])
                    if candidate and candidate["category"]=="npc":
                        entity=candidate
                        scene=plain(contextual[2],300)
                        place=maybe_entity(memory,campaign,scene)
                        if place and place["category"]=="location":
                            scene+=", "+fact_text(place["facts"],LOCATION_VISUAL,700)
            if entity:
                name=entity["name"] + (" in "+plain(contextual[2],300) if scene else "")
                kind="scene" if scene else ("individual" if entity["category"]=="npc" else "location")
            else:
                kind="individual"
            earlier = artwork_for(memory, campaign, kind, name, entity, adopt=True)
            if earlier and not force:
                return {"action":"reply","text":f"✓ Illustration of {name} reused from library.","image":earlier[0],"setting":True}
            try:
                if not entity:
                    raise ValueError("NPC visual facts not yet indexed")
                if entity["category"] == "npc" and (edit or not fact_text(entity["facts"], VISUAL | profiles.VISUAL_KEYS)):
                    prompt = portrait_prompt("", scene or known_scene(memory,campaign,entity))
                else:
                    prompt=entity_prompt(entity,scene=scene or known_scene(memory,campaign,entity))
            except ValueError:
                # A render may finish before memory indexing. Use the existing
                # generated portrait's recorded visible prompt in that case.
                if not earlier or not earlier[2].is_file():
                    raise ValueError("No unique known NPC or saved portrait by that name. Check Obsidian or ask for a description first.")
                old_note = earlier[2]
                saved=old_note.read_text(encoding="utf-8")
                if not generated(saved) or "**Prompt:** " not in saved:
                    raise ValueError("Saved portrait has no readable generation prompt.")
                old_prompt=saved.split("**Prompt:** ",1)[1].strip()[:2400]
                old_prompt=old_prompt.removeprefix(PORTRAIT_QUALITY).removeprefix("score_9, score_8_up, score_7_up, ")
                for style in (PORTRAIT_STYLE, OLD_PORTRAIT_STYLE, "fantasy RPG character portrait, detailed fantasy illustration, expressive face, natural lighting, clothed", "fantasy RPG character portrait, clothed"):
                    old_prompt=old_prompt.removeprefix(style).lstrip(", ")
                prompt=portrait_prompt(old_prompt) if kind=="individual" else old_prompt
        route,reused=cached_art(memory,campaign,kind,name,prompt,entity,force=force,on_rendering=on_rendering,
                                defaults=defaults,edit=edit)
        return {"action":"reply","text":f"✓ Illustration of {name} — "+("reused from library." if reused else "saved to Obsidian."),"image":route,"setting":True}
    except (OSError,ValueError,KeyError,TypeError,HTTPException,sqlite3.Error) as error:
        print("Render failed:",error,flush=True)
        return {"action":"reply","text":"Could not render: "+str(error)[:600]+". Ensure ComfyUI is running.","setting":True}
