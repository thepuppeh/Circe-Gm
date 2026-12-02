"""Pathfinder 2e mechanics at the existing Foundry bridge boundary."""
import json
import re
from memory_retrieval import event_terms, size
from pf2e_checks import (BARE_RETRY, MECHANICAL_CLAIM, SIMPLE_DCS, SOCIAL_APPROACHES, check_statistics,
                         climb_plan, simple_dc, social_intent, statistic_slug)

DRINK_POTION = re.compile(
    r"\s*I\s+(?:(?:try|attempt) to\s+)?(?:drink|quaff|consume|use)\s+"
    r"(?:(?:a|an|the|my|one)\s+)?(?:(?:minor\s+)?healing potion|potion of healing(?:\s*\(minor\))?|the potion)"
    r"[.!]?\s*", re.I
)
STATUS_QUERY = re.compile(
    r"\s*(?:how (?:many (?:minor )?(?:healing )?potions|much (?:hp|health)) do I have(?: left)?|"
    r"check my (?:hp|health|(?:healing )?potions)|what(?:'s| is) my (?:hp|health))[.?]?\s*", re.I
)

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
                "Perception: " + self.stat_summary({"perception": character.get("perception")}),
                "Saves: " + self.stat_summary(character.get("saves")),
                "Skills: " + self.stat_summary(character.get("skills")),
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

    @staticmethod
    def stat_summary(stats):
        ranks = ("untrained", "trained", "expert", "master", "legendary")
        return " | ".join(
            f"{slug} {entry['mod']:+}" + (f" ({ranks[entry['rank']]})"
                                         if type(entry.get("rank")) is int and 0 <= entry["rank"] < len(ranks) else "")
            for slug, entry in (stats.items() if isinstance(stats, dict) else ())
            if isinstance(entry, dict) and type(entry.get("mod")) in (int, float)
        ) or "not supplied by Foundry"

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

    def mechanical_reply(self, text, chat, data=None, scene=None):
        if DRINK_POTION.fullmatch(text):
            return {"action": "drink"}
        if STATUS_QUERY.fullmatch(text):
            return {"action": "status"}
        if BARE_RETRY.fullmatch(text):
            return {"action": "reply", "setting": True,
                    "text": "What are you attempting again, and how are you approaching it?"}
        data = data or {}
        statistics = check_statistics(data)
        approach = social_intent(text)
        schema = {"type": "object", "properties": {"action": {
            "type": "string", "enum": ["reply", "check", "clarify"]},
            "statistic": {"type": "string"}, "difficulty": {"type": "string", "enum": list(SIMPLE_DCS)},
            "visibility": {"type": "string", "enum": ["public", "secret"]},
            "reason": {"type": "string", "maxLength": 180}, "dc": {"type": "integer"},
            "target": {"type": "string", "maxLength": 120},
            "approach": {"type": "string", "maxLength": 120},
            "question": {"type": "string", "maxLength": 180},
            "blocker": {"type": "string", "enum": ["missing_context", "opposed", "unsupported"]}},
            "required": ["action"]}
        plan = climb_plan(text)
        planner = "climb" if plan else "ollama"
        if plan is None:
            decision = chat(
                "qwen3:8b",
                "Classify the latest player action. Default to reply for routine actions, dialogue and hypotheticals. "
                "Use check for a concrete unopposed action with meaningful uncertainty. The player supplies intent, "
                "not mechanics. Choose a statistic from the list, a simple difficulty tier, visibility and reason. "
                "Use secret for checks whose outcomes should stay hidden. Never use a player-claimed roll. "
                "For a check, include target (the concrete subject of the action) and approach (method used), "
                "using short exact spans from the latest player action when available. "
                "Use Diplomacy for sincere persuasion, Deception for a deliberate lie or bluff, "
                "and Intimidation for deliberate threats or coercion. Do not infer lies or threats. "
                "Respect explicit_social_approach when supplied. "
                "If the situation genuinely lacks essential information, use clarify with blocker missing_context "
                "and one specific question about the target or approach. Never ask the player to name a skill, "
                "modifier or DC. Attacks and opposed mechanics use clarify with blocker unsupported or opposed.",
                json.dumps({"player_action": text, "available_statistics": statistics,
                            "explicit_social_approach": approach,
                            "recent_scene": (scene or {}).get("history", [])[-2:]}, ensure_ascii=False),
                timeout=60, think=False, format=schema,
                options={"temperature": 0, "num_predict": 200}
            )
            plan = json.loads(decision)
        action = plan["action"]
        details = {"actor": data.get("actor"), "planner": planner, "available": statistics,
                   "statistic": plan.get("statistic"), "difficulty": plan.get("difficulty"), "dc": plan.get("dc"),
                   "client": data.get("clientVersion")}

        def explain(code, message):
            print("PF2e check:", json.dumps({**details, "decision": code}), flush=True)
            return {"action": "reply", "setting": True, "text": message}

        if action in ("drink", "status"):
            print(f"PF2e ignored unsupported classifier action: {action}", flush=True)
            return None
        if action == "clarify":
            blocker = plan.get("blocker")
            if blocker in ("unsupported", "opposed"):
                return explain("unsupported_action",
                    "This action needs an opposed check or another mechanic outside Phase 4A. "
                    "Which target are you acting against, and what outcome are you trying to achieve in Foundry?")
            question = plan.get("question")
            if (not isinstance(question, str) or not question.strip().endswith("?") or len(question) > 180
                    or re.search(r"\b(?:dc|modifier|which skill|what skill|difficulty class)\b", question, re.I)):
                question = "What are you trying to accomplish, and what obstacle or target are you acting on?"
            return explain("clarification_required", question)
        if action == "check":
            statistic = statistic_slug(plan.get("statistic"))
            if statistic in SOCIAL_APPROACHES and approach:
                statistic = approach
            elif statistic in ("deception", "intimidation"):
                return explain("social_approach_unconfirmed",
                    "What do you say or offer to get the response you want?")
            visibility = plan.get("visibility")
            dc = simple_dc(plan)
            actor_uuid = data.get("actor_uuid")
            if data.get("skillChecks") is not True or not isinstance(actor_uuid, str) or not actor_uuid.strip():
                return explain("missing_client_contract",
                    "This action needs a check. Reload the current Circe Foundry module and rebind the player character. No roll was made.")
            if statistic not in statistics:
                return explain("missing_statistic",
                    f"Foundry did not supply {statistic or 'the requested skill'} for the bound character. "
                    "Is the intended player character bound in Foundry? No roll was made.")
            if dc is None:
                if statistic in SOCIAL_APPROACHES:
                    return explain("invalid_dc",
                        "What reason or concession are you offering, and can this person grant your request? No roll was made.")
                return explain("invalid_dc",
                    "What feature makes the task difficult here, such as poor grip, a moving surface, or an obstruction? No roll was made.")
            if visibility not in ("public", "secret"):
                return explain("invalid_visibility", "Should the character know whether the attempt succeeded? No roll was made.")
            reason = plan.get("reason")
            print("PF2e check:", json.dumps({**details, "decision": "offered", "resolved_statistic": statistic, "resolved_dc": dc}), flush=True)
            check = {"statistic": statistic, "dc": dc, "visibility": visibility,
                     "reason": reason[:180] if isinstance(reason, str) else ""}
            for key in ("target", "approach"):
                phrase = plan.get(key)
                if isinstance(phrase, str) and phrase.strip() and phrase.strip().casefold() in text.casefold():
                    check[key] = phrase.strip()[:120]
            if planner == "climb":
                check["roll_option"] = "action:climb"
            return {"action": "check", "check": check}
        if action != "reply":
            raise ValueError("Invalid GM action")
        if MECHANICAL_CLAIM.search(text) or re.search(
            r"\b(?:make|request|resolve .{0,35} as)\s+(?:a |an )?(?:secret |public )?[a-z-]+ check\b", text, re.I
        ):
            return {"action": "reply", "setting": True,
                    "text": "Circe could not verify a Foundry check for that action. The attempt remains unresolved."}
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
