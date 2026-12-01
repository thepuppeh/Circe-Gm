"""Pathfinder 2e mechanics at the existing Foundry bridge boundary."""
import json
import re
from memory_retrieval import event_terms, size


class PF2eFoundryAdapter:
    identity = 'You are Circe, an experienced Pathfinder Second Edition Gamemaster.'
    setting_guidance = """When the player first meaningfully encounters an individual NPC, introduce
their observable ancestry (e.g. human, elf, dwarf, goblin, orc, leshy, nagaji,
kitsune, tengu), apparent age, skin/fur/scale/feather colour as appropriate,
hair or equivalent, build, and one or two distinctive visible features.
Describe these naturally in prose, not a checklist. Include visible clothing
and equipment appropriate to the local culture, climate, role and circumstances.
Golarion is ancestrally diverse: do not default everyone to human or elf;
choose ancestries and appearances that make sense for the setting and individual.
Do not infer personality, morality, culture or allegiance from skin colour or
ancestry. If ancestry is genuinely concealed or ambiguous, describe visible
features without revealing secrets. For familiar NPCs, preserve established
ancestry, complexion, anatomy, and appearance; only mention changes or repeat
details when relevant or requested. If an earlier description left a visible
feature unspecified, establish it when the player next examines the NPC.
Describe creatures using their actual visible species-specific anatomy.
Ground scenery and appearances in established region, location, time, weather
and local architecture when known; do not fabricate official canon.
"""
    rules_guidance = """
RULES:
Follow Pathfinder 2e Remastered principles.
Use supplied character statistics as authoritative facts.
Never invent dice results, inventory changes or mechanical outcomes.
Do not grant success simply because the player declares it. Refuse impossible
or invalid actions and enforce character sheet limitations. If a valid action
has uncertainty, request an appropriate check; never fabricate the roll.
NPCs can refuse requests, and a successful check cannot make an impossible
outcome possible. Do not waive costs, requirements, consequences or travel time.
If a mechanical action is unsupported, explain or request the
necessary information instead of inventing success.
Hypothetical questions are not actual actions or changes to state.
"""

    def accepts_payload(self, data):
        return (
            isinstance(data, dict)
            and isinstance(data.get("actor"), str)
            and all(type(data.get(key)) is int for key in ("hp", "maxHp", "potions"))
        )

    def character_command(self, text, data):
        character = data.get("character")
        if not isinstance(character, dict):
            return None
        if re.fullmatch(r"\(\s*(?:my )?character(?:\s+(?:sheet|status))?\s*\)", text, re.I):
            attributes = character.get("attributes", {})
            hp = character.get("hp", {})
            stats = " | ".join(f"{k.upper()} {v:+}" for k,v in attributes.items() if type(v) in (int,float))
            lines = [
                "✓ Live Foundry character sheet",
                f"{character.get('name')} — Level {character.get('level')} {character.get('ancestry','')} {character.get('class','')}",
                f"HP {hp.get('current')}/{hp.get('max')} | AC {character.get('ac')}",
                stats,
                f"Background: {character.get('background','Not recorded')} | Heritage: {character.get('heritage','Not recorded')}",
                f"Inventory: {len(character.get('inventory',[]))} entries; Feats: {len(character.get('feats',[]))}; Spells: {len(character.get('spells',[]))}",
            ]
            return "\n".join(lines)
        if re.fullmatch(r"\(\s*(?:my )?inventory\s*\)",text,re.I):
            items = character.get("inventory",[])
            coins = character.get("currency") or {}
            lines = [f"✓ {character.get('name')}'s live inventory"]
            if coins:
                lines.append("Currency: " + " | ".join(f"{coins.get(k,0)} {k}" for k in ("pp","gp","sp","cp")))
            for item in items:
                lines.append(f"- {item.get('name')} × {item.get('quantity',1)}")
            return "\n".join(lines)
        return None

    def character_state(self, data, text="", limit=None, *, scene=False):
        character_state = {key: data.get(key) for key in ("actor", "hp", "maxHp", "potions")}
        if limit is not None and size(character_state) > limit:
            character_state.pop("actor")
            for key in ("potions", "maxHp", "hp"):
                if size(character_state) <= limit:
                    break
                character_state.pop(key)
        sheet = data.get("character")
        if not isinstance(sheet, dict):
            return character_state
        terms = set(event_terms(text))
        if scene and not re.search(
            r"\b(?:attack|strike|cast|prepare|equip|draw|wield|check|roll|saves?|skill|combat|"
            r"spell\w*|feat\w*|inventory|equipment|weapon\w*|armor|currency|coins?|languages?|"
            r"stat\w*|damage|heal\w*|ability|abilities|what can i (?:do|use))\b", text, re.I
        ):
            optional = {"inventory", "spells", "spellcasting", "feats", "currency", "skills"}
            sheet = {key: value for key, value in sheet.items() if key not in optional or terms.intersection(
                event_terms(key + " " + json.dumps(value, ensure_ascii=False), limit=None)
            )}
        character_state["live_foundry_sheet"] = sheet
        if limit is None or size(character_state) <= limit:
            return character_state
        selected = {}
        character_state["live_foundry_sheet"] = selected
        priority = ("name", "level", "class", "ancestry", "heritage", "hp", "ac")
        scores = {
            key: len(terms.intersection(event_terms(key + " " + json.dumps(value, ensure_ascii=False), limit=None)))
            for key, value in sheet.items()
        }
        fields = sorted(sheet, key=lambda key: (key not in priority, -scores[key], isinstance(sheet[key], list)))
        for key in fields:
            value = sheet[key]
            selected[key] = value
            if size(character_state) <= limit:
                continue
            if isinstance(value, list):
                ordered = sorted(value, key=lambda entry: len(terms.intersection(
                    event_terms(json.dumps(entry, ensure_ascii=False))
                )), reverse=True)
                entries = []
                selected[key] = entries
                remaining = limit - size(character_state)
                for entry in ordered:
                    cost = size(entry) + (2 if entries else 0)
                    if cost <= remaining:
                        entries.append(entry)
                        remaining -= cost
                if entries:
                    continue
            del selected[key]
        if size(character_state) > limit:
            del character_state["live_foundry_sheet"]
        return character_state

    def character_context(self, data, text="", limit=None):
        return self.character_prompt(self.character_state(data, text, limit))

    def character_prompt(self, character_state):
        context = "\n\nCURRENT CHARACTER STATE (authoritative):\n" + json.dumps(character_state,ensure_ascii=False)
        context += "\nThe live Foundry sheet overrides all past descriptions and guesses about the player character. Do not invent missing character details. The old potion tester is not the player character. Use actual stats, equipment, ancestry, class, skills and spells when relevant."
        return context

    def mechanical_reply(self, text, chat):
        schema = {"type": "object", "properties": {"action": {
            "type": "string", "enum": ["drink", "status", "reply"]}},
            "required": ["action"]}
        decision = chat(
            "qwen3:8b",
            "Classify only the player's message. Default to reply for story, NPCs, "
            "looking around, tavern orders, asking names, and continuing the scene. "
            "Drink only for an explicit present attempt to consume a minor healing potion, "
            "regardless of availability. Status for asking about HP or checking healing potions. "
            "For hypotheticals, negations, dialogue, unclear references, other items or any other action use reply.",
            text, timeout=60, think=False, format=schema,
            options={"temperature": 0, "num_predict": 50}
        )
        action = json.loads(decision)["action"]
        if action in ("drink", "status"):
            return {"action": action}
        if action != "reply":
            raise ValueError("Invalid GM action")
        return None

    def log_payload(self, data):
        print(f"{data['actor']}: {data['hp']}/{data['maxHp']} HP, {data['potions']} minor healing potion(s).", flush=True)

    def log_character(self, data):
        if isinstance(data.get("character"),dict):
            c=data["character"]
            print(f"Live sheet: {c.get('name')} | Level {c.get('level')} {c.get('class')} | AC {c.get('ac')}",flush=True)

    def direct_action(self, action):
        if action == "drink":
            return {"action": "drink"}
        return None
