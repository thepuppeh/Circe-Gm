"""Local ComfyUI image generation from player-known campaign facts."""
import hashlib
import json
import os
import re
import secrets
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from campaign_memory import CATEGORIES, safe_name, md, plain, metadata, generated, atomic_write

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
        raise ValueError(f"ComfyUI returned HTTP {e.code}: {detail}") from e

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

def safe_id(value):
    label = re.sub(r"[^a-z0-9_-]+", "-", value.lower()).strip("-")[:45] or "entity"
    return label + "-" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:10]

def select_entity(memory, campaign, name):
    name = name.strip().casefold()
    match = [e for e in memory.entities(campaign) if e["category"] in ("npc","location") and name in {e["name"].casefold(), *(a.casefold() for a in e["aliases"])}]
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
    visual=fact_text(entity["facts"],VISUAL,2000)
    if not visual and not extra:
        raise ValueError("No saved visual description yet. Ask Circe to describe this character or location first, then wait for memory to be indexed.")
    if entity["category"] == "location":
        return "score_9, score_8_up, score_7_up, fantasy RPG location, detailed environmental illustration, cinematic composition, " + visual
    # Known identity is first; extra details are restricted by the encounter classifier.
    return portrait_prompt(", ".join(v for v in (visual,extra) if v),scene)

def workflow(prompt, seed, prefix):
    def node(typ, **inputs):
        return {"class_type":typ,"inputs":inputs}
    portrait=PORTRAIT_STYLE in prompt
    source="8" if portrait else "1"
    graph={
        "1": node("CheckpointLoaderSimple",ckpt_name=CHECKPOINT),
        "2": node("CLIPTextEncode",clip=[source,1],text=prompt),
        "3": node("CLIPTextEncode",clip=[source,1],text="score_4, score_5, score_6, low quality, blurry, bad anatomy, text, watermark" + (PORTRAIT_NEGATIVE if portrait else "")),
        "4": node("EmptyLatentImage",width=832 if portrait else 1024,height=1216 if portrait else 1024,batch_size=1),
        "5": node("KSampler",model=[source,0],positive=["2",0],negative=["3",0],latent_image=["4",0],seed=seed,steps=30,cfg=6,sampler_name="euler_ancestral",scheduler="normal",denoise=1.0),
        "6": node("VAEDecode",samples=["5",0],vae=["1",2]),
        "7": node("SaveImage",images=["6",0],filename_prefix=prefix)
    }
    if portrait:
        graph["8"]=node("LoraLoader",model=["1",0],clip=["1",1],lora_name=LORA,strength_model=0.6,strength_clip=0.65)
    return graph

def render_image(prompt, seed, prefix):
    if PORTRAIT_STYLE in prompt and LORA not in lora_list():
        raise ValueError("Missing portrait LoRA: " + LORA + ". Place it in ComfyUI/models/loras and refresh ComfyUI.")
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
    name = norm_name(value)
    if re.search(r"\bgoblins?\b",name):
        return "goblin"
    aliases = {"goblins":"goblin","orcs":"orc","kobolds":"kobold","wolves":"wolf","skeletons":"skeleton","zombies":"zombie","giant rats":"giant rat"}
    return aliases.get(name,name)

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

def entity_art_links(memory,campaign,entity):
    kind="individual" if entity["category"]=="npc" else "location"
    for label in [entity["name"],*entity.get("aliases",[])]:
        _,image,note=current_art(memory,campaign,kind,label)
        if not image.is_file() or image.stat().st_size <= 32:
            continue
        entity_rel=f"{CATEGORIES[entity['category']]}/{safe_name(campaign)}/{safe_name(entity['name'])}"
        backlink=f"[[{memory.link_prefix+entity_rel}|{safe_name(entity['name'])}]]"
        if note.is_file():
            text=note.read_text(encoding="utf-8")
            if generated(text) and backlink not in text:
                # Repair standalone illustration notes when the canonical identity
                # is finally known (or an NPC has been renamed).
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
    return None

def refresh_character_note(memory,campaign):
    # Export is also called after asynchronous indexing, so an early portrait
    # will be linked when the character name is established.
    if hasattr(memory,"export"):
        try:
            memory.export(campaign, force_art=True)
        except (OSError,ValueError) as error:
            print("Portrait note refresh deferred:",error,flush=True)

def cached_art(memory,campaign,kind,name,prompt,entity=None,force=False):
    route,image,note=current_art(memory,campaign,kind,name)
    if not force and image.is_file() and image.stat().st_size > 32:
        print("Reusing illustration:",name,flush=True)
        return route,True
    if not force and entity and kind == "individual":
        for alias in entity.get("aliases",[]):
            old_route,old_image,_=current_art(memory,campaign,kind,alias)
            if old_image.is_file() and old_image.stat().st_size > 32:
                print("Reusing earlier alias illustration:",alias,flush=True)
                return old_route,True
    base_route,base_image,base_note=art_paths(memory,campaign,kind,name)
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
    print(f"Rendering {name} using {CHECKPOINT}...",flush=True)
    data=render_image(prompt,seed,"Circe/"+safe_id(name))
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
    if PORTRAIT_STYLE in prompt:
        content+=f"LoRA: {md(LORA)} (0.60 / 0.65)\n\n"
    content+=f"Type: {kind}\n\nGenerated: {datetime.now().astimezone().isoformat(timespec='seconds')}\n\nCheckpoint: {md(CHECKPOINT)}\n\nSeed: {seed}\n\n**Prompt:** {md(prompt)}\n"
    atomic_write(note,content)
    if pointer:
        pointer_temp=pointer.with_suffix(".tmp")
        pointer_temp.write_text(json.dumps({"filename":image.name}),encoding="utf-8")
        pointer_temp.replace(pointer)
    print("Illustration saved:",note,flush=True)
    if kind in ("individual","location"):
        refresh_character_note(memory,campaign)
    return route,False

SCHEMA={"type":"object","properties":{
    "kind":{"type":"string","enum":["none","species","individual"]},
    "name":{"type":"string"},
    "species":{"type":"string"},
    "appearance":{"type":"string"},
    "scene":{"type":"string"}
},"required":["kind","name","species","appearance","scene"]}

AUTO_PROMPT="""Identify at most ONE newly encountered visible creature or person from the latest player action and GM narration. The previous exchanges are context only. Return none for ongoing conversation with the same already encountered person, repeated attack rounds, background crowds, distant rumors, a hypothetical or a name merely mentioned. A newly appeared generic foe or group (such as goblins or wolves) is species: output its generic SINGULAR creature type, not a place, number, adjective, title or name; appearance should be empty. A new named or distinctive person the player directly meets, speaks to or singles out is individual. If the player specifically talks directly with a previously generic goblin, use individual, with a stable identifying label such as an established name or a distinctive label from narration. Do not turn every anonymous enemy attacked in combat into an individual. Keep a known NPC's canonical name whenever possible. For individual, species is the explicitly established ancestry; never guess human. Appearance includes only visible, nonsexual details established in the exchange or recent scene, especially complexion, species-specific anatomy, hair, eyes, build, clothing. Do not contradict known NPC facts; include new details only if consistent. Scene is a short visible setting description from the latest exchange or immediately preceding scene: named place, region, architecture, time, weather, lighting and surroundings only when established. No guessed canon or secrets; empty if unknown, and empty for species or none. If no new relevant encounter, return none. Never use out-of-character discussion as an encounter."""

def auto_art(memory,campaign,player,reply,history,classifier):
    if not auto_enabled() or not memory:
        return {"action":"reply","text":"","setting":True}
    known=[{"name":e["name"],"aliases":e["aliases"],"species":e["facts"].get("species",e["facts"].get("ancestry","")),"appearance":fact_text(e["facts"],VISUAL,600)} for e in memory.entities(campaign) if e["category"]=="npc"][:35]
    data=json.dumps({"latest_player":player,"latest_gm":reply,"recent":history[-2:],"known_npcs":known},ensure_ascii=False)
    decision=json.loads(classifier("qwen3:8b",AUTO_PROMPT,data,timeout=50,think=False,format=SCHEMA,options={"temperature":0,"num_predict":480}))
    kind=decision.get("kind")
    if kind not in ("species","individual"):
        return {"action":"reply","text":"","setting":True}
    if kind=="species":
        name=species_name(plain(decision.get("species") or decision.get("name"),80))
        if not name:
            return {"action":"reply","text":"","setting":True}
        entity=None
        prompt="score_9, score_8_up, score_7_up, fantasy RPG creature illustration, full body " + name + ", neutral pose, detailed fantasy art, plain background"
    else:
        name=plain(decision.get("name"),100)
        if not name:
            return {"action":"reply","text":"","setting":True}
        entity=maybe_entity(memory,campaign,name)
        scene=plain(decision.get("scene"),700) or known_scene(memory,campaign,entity)
        appearance=plain(decision.get("appearance"),850)
        ancestry=plain(decision.get("species"),80)
        if entity:
            name=entity["name"]
            if any(entity["facts"].get(k) for k in ("ancestry","species","race")):
                ancestry=""
            prompt=entity_prompt(entity,scene=scene,extra=", ".join(v for v in (ancestry,appearance) if v))
        else:
            prompt=portrait_prompt(", ".join(v for v in (ancestry,appearance) if v) or "fantasy person",scene)
    route,reused=cached_art(memory,campaign,kind,name,prompt,entity)
    return {"action":"reply","text":name,"image":route,"setting":True,"cached":reused}

def command(memory,campaign,text):
    switch=re.fullmatch(r"\(\s*auto\s+art\s+(on|off|status)\s*\)",text,re.I)
    if switch:
        value=switch[1].lower()
        if value != "status":
            set_auto(value=="on")
        return {"action":"reply","text":"✓ Automatic illustrations "+("enabled." if auto_enabled() else "disabled."),"setting":True}
    match=re.fullmatch(r"\(\s*render\s+(.+?)\s*\)",text,re.I)
    if not match:
        return None
    try:
        name=match.group(1).strip()
        force=False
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
            try:
                if not entity:
                    raise ValueError("NPC visual facts not yet indexed")
                prompt=entity_prompt(entity,scene=scene or known_scene(memory,campaign,entity))
            except ValueError:
                # A render may finish before memory indexing. Use the existing
                # generated portrait's recorded visible prompt in that case.
                _,old_image,old_note=current_art(memory,campaign,kind,name)
                if not old_image.is_file() or not old_note.is_file():
                    raise ValueError("No unique known NPC or saved portrait by that name. Check Obsidian or ask for a description first.")
                saved=old_note.read_text(encoding="utf-8")
                if not generated(saved) or "**Prompt:** " not in saved:
                    raise ValueError("Saved portrait has no readable generation prompt.")
                old_prompt=saved.split("**Prompt:** ",1)[1].strip()[:2400]
                old_prompt=old_prompt.removeprefix(PORTRAIT_QUALITY).removeprefix("score_9, score_8_up, score_7_up, ")
                for style in (PORTRAIT_STYLE, OLD_PORTRAIT_STYLE, "fantasy RPG character portrait, detailed fantasy illustration, expressive face, natural lighting, clothed", "fantasy RPG character portrait, clothed"):
                    old_prompt=old_prompt.removeprefix(style).lstrip(", ")
                prompt=portrait_prompt(old_prompt) if kind=="individual" else old_prompt
        route,reused=cached_art(memory,campaign,kind,name,prompt,entity,force=force)
        return {"action":"reply","text":f"✓ Illustration of {name} — "+("reused from library." if reused else "saved to Obsidian."),"image":route,"setting":True}
    except (OSError,ValueError,KeyError,TypeError) as error:
        print("Render failed:",error,flush=True)
        return {"action":"reply","text":"Could not render: "+str(error)[:600]+". Ensure ComfyUI is running.","setting":True}
