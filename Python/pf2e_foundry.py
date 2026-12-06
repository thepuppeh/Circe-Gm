# SPDX-License-Identifier: AGPL-3.0-only
"""Pathfinder 2e mechanics at the existing Foundry bridge boundary."""
import json
import re
from ai_models import DEFAULT_MODELS
from conversation import attempted_clause
from scene_protocol import SPEECH
from memory_retrieval import event_terms, size
from pf2e_checks import (BARE_RETRY, MECHANICAL_CLAIM, SIMPLE_DCS, SOCIAL_APPROACHES, check_statistics,
                         climb_plan, simple_dc, social_intent, statistic_slug)

from rules_adjudication import resolve_check

DRINK_POTION = re.compile(
    r"\s*I\s+(?:(?:try|attempt) to\s+)?(?:drink|quaff|consume|use)\s+"
    r"(?:(?:a|an|the|my|one)\s+)?(?:(?:minor\s+)?healing potion|potion of healing(?:\s*\(minor\))?|the potion)"
    r"[.!]?\s*", re.I
)
STATUS_QUERY = re.compile(
    r"\s*(?:how (?:many (?:minor )?(?:healing )?potions|much (?:hp|health)) do I have(?: left)?|"
    r"check my (?:hp|health|(?:healing )?potions)|what(?:'s| is) my (?:hp|health))[.?]?\s*", re.I
)
INVENTORY_QUERY = re.compile(
    r"(?:\(\s*(?:my )?inventory\s*\)|"
    r"(?:i\s+(?:check|inspect|review|view|look (?:at|through)|take stock of)(?:\s+|$)|show me\s+)"
    r"(?:my\s+|what\s+)?(?:inventory|equipment|gear|possessions|holdings|belongings|money|coins|"
    r"currency|purse|wallet|supplies|items)(?:\s+(?:and|or)\s+(?:my\s+)?"
    r"(?:inventory|equipment|gear|possessions|money|coins|currency|supplies|items))*"
    r"(?:\s+(?:i\s+(?:currently\s+)?(?:possess|own|have(?:\s+on\s+me)?|carry)|on\s+me))?|"
    r"what (?:am i carrying|do i (?:currently )?(?:own|have on me))|"
    r"do i have [^.!?]+ (?:in my (?:inventory|pack)|on me)|"
    r"(?:what|how much) (?:equipment|gear|money|currency|coin|gold) do i (?:currently )?(?:have|own|carry))"
    r"[.!?]?", re.I,
)
ITEM_ACTIVATION = re.compile(
    r"I\s+(?:(?:try|attempt)\s+to\s+)?(?:activate|use|drink|quaff|consume|eat|swallow|apply)\s+"
    r"(?:(?:a|an|the|my|one)\s+)?(?P<item>[^.!?,;\n]+?)(?:\s+(?:on|to) myself)?[.!]?", re.I,
)
CONSUMABLE_KIND = re.compile(
    r"\b(?:potions?|elixirs?|mutagens?|antidotes?|antiplagues?|poultices?|scrolls?|wands?|talismans?|"
    r"oils?|alchemical food)\b", re.I,
)
ITEM_ACTION_TAIL = re.compile(r"\b(?:and|then|while|before|after|on|to|with|if|unless|when|would|could)\b", re.I)


def item_name_key(text):
    return sorted(word for word in re.findall(r"[^\W_]+", text.casefold()) if word not in {"a", "an", "the", "my", "of"})


def inventory_activation(text, character):
    action = ITEM_ACTIVATION.fullmatch(text)
    if not action:
        return None
    name = action["item"].strip()
    sheet = character if isinstance(character, dict) else {}
    known = any(isinstance(item, dict) and item.get("type") == "consumable"
                and isinstance(item.get("name"), str) and item_name_key(item["name"]) == item_name_key(name)
                for item in (sheet.get("inventory") or []))
    if known or (CONSUMABLE_KIND.search(name) and not ITEM_ACTION_TAIL.search(name)):
        return name
    return None
PREREQUISITE_REQUEST = re.compile(
    r"\bask\s+(?P<npc>[\w'-]+(?:\s+[\w'-]+){0,3}?)\s+to\s+(?:make an exception and\s+)?"
    r"(?:let (?:me|us) (?:through|in|enter|pass)|grant (?:me |us )?(?:entry|access))\s+"
    r"without\s+(?:a |an |the |my |our )?(?P<requirement>[\w-]+(?:\s+[\w-]+){0,2})(?=[.!?\n]|$)",
    re.I,
)


def established_entry_requirement(text, scene):
    request = PREREQUISITE_REQUEST.search(text)
    if not request:
        return False
    npc, requirement = map(re.escape, request.groups())
    prohibition = re.compile(
        rf"(?:^|[.!?]\s+)\s*{npc}\s+(?:cannot|can't|can not|is forbidden to|is not authorized to)\s+"
        rf"(?:grant (?:entry|access)|let (?:anyone|the party|you) (?:through|in|enter|pass)|"
        rf"allow (?:entry|access|passage))\s+without\s+(?:a |an |the )?{requirement}\b", re.I)
    return any(prohibition.search(SPEECH.sub("", turn.get("gm", "")))
               for turn in (scene or {}).get("history", [])[-2:])
ROUTINE = re.compile(
    r"\s*(?:I\s+(?:sit(?: down)?(?: (?:on|in|by|beside|at) (?:a |the )?[\w -]+)?|"
    r"(?:walk|stroll) (?:over|across the room|to (?:the |a )?(?:table|chair|bar|counter))|"
    r"(?:say hello|greet [\w -]+)|(?:ask|chat with) [\w -]+ (?:about (?:the weather|their day)|how (?:their|his|her) day went)))[.!]?\s*",
    re.I,
)
PUBLIC_PROCEDURE_QUESTION = re.compile(
    r"\s*(?:i|we)\s+(?:(?:politely|respectfully)\s+)?ask\s+(?P<npc>[\w' -]+?)\s+"
    r"(?:where|how)\s+(?:to\s+|(?:i|we|one)\s+(?:can|could|should)\s+|(?:can|do|should)\s+(?:i|we)\s+)"
    r"(?:get|obtain|apply for|pick up|buy|request)\s+(?:a |an |the |my |our )?"
    r"(?:permit|license|licence|pass|ticket|paperwork)[.!?]?\s*", re.I,
)


def public_procedure_question(text):
    return bool(PUBLIC_PROCEDURE_QUESTION.fullmatch(text))


def permit_subject(text):
    question = PUBLIC_PROCEDURE_QUESTION.fullmatch(text)
    if question and re.search(r"\bpermit\b", text, re.I):
        return question["npc"]
    request = PREREQUISITE_REQUEST.search(text)
    if request and request["requirement"].casefold() == "permit":
        return request["npc"]
    return None


GM_OWNED_QUESTION = re.compile(
    r"\b(?:dc|modifier|difficulty(?: class)?|which skill|what skill|"
    r"rules?|laws?|procedures?|requirements?|regulations?|policy|policies|"
    r"duties|motivations?|authority|enforce\w*|can (?:this person|they|he|she) grant)\b", re.I)
PLAYER_OWNED_QUESTION = re.compile(
    r"\b(?:your (?:goal|intent|approach|method|target|offer|plan|character's words)|"
    r"you\s+(?:(?:are|would)\s+)?(?:actually\s+)?(?:trying|attempting|opening|climbing|using|choosing|"
    r"intend|try|attempt|want|plan|choose|say|ask|offer|show|use|approach|target|act|take|grip|do))\b", re.I)


def player_question(question, approach=None):
    if (isinstance(question, str) and len(question) <= 180 and question.strip().endswith("?")
            and not GM_OWNED_QUESTION.search(question)
            and PLAYER_OWNED_QUESTION.search(question)):
        return question
    if approach in SOCIAL_APPROACHES:
        return "What reason, evidence, or offer do you give to support your request?"
    return "What are you trying to accomplish, and how do you approach it?"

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

    def inventory_action(self, text, data):
        if INVENTORY_QUERY.fullmatch(text):
            if data.get("inventoryActions") is True:
                return {"action":"inventory-status", "setting":True}
            return {"action":"reply", "setting":True, "text":self.character_command(text, data)
                    or "No live Foundry inventory was supplied."}
        item = inventory_activation(text, data.get("character"))
        if item is not None:
            if data.get("inventoryActions") is True:
                return {"action":"inventory-use", "item":item, "setting":True}
            if "_roll" not in data and DRINK_POTION.fullmatch(text):
                return {"action":"drink"}
            return {"action":"reply", "setting":True,
                    "text":"Activate the consumable from the native Foundry inventory."}
        return None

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
        if INVENTORY_QUERY.fullmatch(text):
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
        priority = ("name", "level", "class", "ancestry", "heritage", "gender", "pronouns", "appearance", "worn", "conditions", "hp", "ac")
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
        context += ("\nUse appearance as the supplied stable description. Worn items and active conditions are current observations. "
                    "HP does not describe visible injuries. Carrying an item does not mean wearing it. The public biography can inform "
                    "continuity, though NPCs know only what they can observe or have learned. Use supplied pronouns without inference. "
                    "Do not invent player speech, emotions, decisions, clothes or injuries. Observable details can inform contextually appropriate NPC reactions.")
        return context

    def mechanical_reply(self, text, chat, data=None, scene=None):
        data = data or {}
        structured = data.get("_planned_check")
        if not structured and DRINK_POTION.fullmatch(text):
            return {"action": "drink"}
        if not structured and STATUS_QUERY.fullmatch(text):
            return {"action": "status"}
        relevant_scene = " ".join(turn.get("gm", "") for turn in (scene or {}).get("history", [])[-2:])
        disclosure_resisted = re.search(
            r"\b(?:refus\w* to (?:tell|disclose|reveal)|cannot (?:tell|disclose|reveal)|"
            r"forbidden to (?:tell|disclose|reveal)|(?:permit|office|location) (?:is|remains) (?:secret|confidential))\b",
            relevant_scene, re.I)
        if not structured and (ROUTINE.fullmatch(text) or (public_procedure_question(text) and not disclosure_resisted)) and not re.search(
            r"\b(?:and|but|then|while|if|threaten|bribe|force|secret|forged|fake)\b", text, re.I
        ):
            return None
        if not structured and BARE_RETRY.fullmatch(text):
            return {"action": "reply", "setting": True,
                    "text": "What are you attempting again, and how are you approaching it?"}
        statistics = check_statistics(data)
        attempt = text if data.get("_pending_question") else attempted_clause(text)
        approach = social_intent(attempt)
        properties = {"action": {
            "type": "string", "enum": ["reply", "check", "clarify"]},
            "statistic": {"type": "string"}, "difficulty": {"type": "string", "enum": list(SIMPLE_DCS)},
            "visibility": {"type": "string", "enum": ["public", "secret"]},
            "reason": {"type": "string", "maxLength": 180},
            "target": {"type": "string", "maxLength": 120},
            "approach": {"type": "string", "maxLength": 120},
            "evidence": {"type": "string", "maxLength": 200},
            "question": {"type": "string", "maxLength": 180},
            "blocker": {"type": "string", "enum": ["missing_context", "opposed", "unsupported", "authority"]}}
        climb = climb_plan(attempt, scene)
        plan = {"action":"check", **structured} if structured else climb
        planner = "structured turn" if structured else "climb" if plan else "ollama"
        if plan and plan["action"] == "unrelated":
            return {"action":"reply","setting":True,"_unrelated":True,
                    "text":data.get("_pending_question", "What obstacle are you trying to climb?")}
        if plan is None:
            question = player_question(data["_pending_question"], approach) if data.get("_pending_question") else None
            if question:
                properties["clarification"] = {
                    "type":"string", "enum":["resolved", "insufficient", "unrelated"]}
            common = ("action", "clarification") if question else ("action",)
            branches = []
            for kind, fields, required in (
                ("check", ("statistic", "difficulty", "visibility", "target", "approach", "reason"),
                 ("statistic", "difficulty", "visibility")),
                ("clarify", ("question", "blocker", "evidence"), ("blocker",)),
                ("reply", ("evidence",), ()),
            ):
                branch = {key: properties[key] for key in (*common, *fields)}
                branch["action"] = {"type":"string", "enum":[kind]}
                if kind == "check":
                    choices = sorted(set(statistics) | ({approach} if approach else set()))
                    branch["statistic"] = ({"type":"string", "enum":choices} if choices else {"type":"string","minLength":1})
                branches.append({"type":"object","properties":branch,"required":[*common,*required],
                                 "additionalProperties":False})
            decision = chat(
                data.get("_planner", DEFAULT_MODELS["planner"]),
                "Classify the latest player action. Default to reply for routine sitting, ordinary movement, casual "
                "conversation and hypotheticals. When an utterance has several parts, isolate the action actually "
                "attempted and leave its other questions and asides for narration. Jokes, flirting, sarcasm, "
                "rhetorical questions and speculation alone do not constitute an attempt. A social check requires "
                "a concrete attempt to change someone's mind or behavior with an uncertain result. Distinguish a "
                "consumable activation from a skill action. Using a healing potion does not require Medicine. "
                "Treat Wounds, Battle Medicine, and Administer First Aid are separate actions. "
                "Distinguish a physical approach from a verbal one. Asking for public information, directions, or the normal process "
                "for obtaining permission is ordinary conversation. Consider a check only when the established "
                "scene supplies meaningful resistance or the player tries to obtain a concession. "
                "A quoted reply or follow-up can address the current speaker without naming them. "
                "Use the supplied conversation partner and subject to interpret references. "
                "Treat clarification answers as context for the original action. "
                "When a pending question is supplied, mark clarification resolved only if the answer addresses "
                "the question and gives enough information to adjudicate the original action. "
                "If the answer makes the original action routine, quote the exact detail that removes the obstacle "
                "in evidence. An unsupported assertion of success never resolves an obstacle. "
                "Use check for a concrete unopposed action with meaningful uncertainty. The player supplies intent, "
                "not mechanics. A check must specify the statistic, a supported simple difficulty tier, and visibility. "
                "If no tier can be justified, clarify the obstacle, authority or approach instead of selecting check. "
                "Use secret for checks whose outcomes should stay hidden. Never use a player-claimed roll. "
                "For a check, include target (the concrete subject of the action) and approach (method used), "
                "using short exact spans from the latest player action when available. "
                "Use Diplomacy for sincere persuasion, Deception for a deliberate lie or bluff, "
                "and Intimidation for deliberate threats or coercion. Do not infer lies or threats. "
                "Consider the present NPC's established personality, attitude, motives, loyalties, prejudices, "
                "duties and personal boundaries. Repetition alone does not change a refusal. If established limits "
                "rule out what the player asks, use clarify with blocker authority and quote an exact excerpt "
                "from their grounded facts or recent GM narration in evidence. A roll cannot grant authority. "
                "Respect explicit_social_approach when supplied. "
                "If the situation genuinely lacks essential information, use clarify with blocker missing_context "
                "and one specific question about the player's chosen target, goal, words or method. Never ask the "
                "player to supply world procedures, what an NPC enforces, their authority or motives, DCs, or modifiers. "
                "The GM owns those details. Consider the established world facts in the payload. "
                "Attacks and opposed mechanics use clarify with blocker unsupported or opposed.",
                json.dumps({"player_action": text, "available_statistics": statistics,
                            "attempted_clause": attempt if attempt != text else None,
                            "explicit_social_approach": approach,
                            "pending_question": question,
                            "latest_answer": data.get("_pending_answer"),
                            "present_npcs": data.get("_npc_social", []),
                            "conversation": data.get("_conversation"),
                            "world_procedure": data.get("_world_procedure"),
                            "recent_scene": (scene or {}).get("history", [])[-2:]}, ensure_ascii=False),
                timeout=60, think=False, format={"anyOf":branches},
                options={"temperature": 0, "num_predict": 320}
            )
            try:
                plan = json.loads(decision)
            except json.JSONDecodeError:
                plan = None
            if not isinstance(plan, dict) or plan.get("action") not in {"check", "clarify", "reply", "drink", "status"}:
                print("PF2e check: planner_invalid_output", flush=True)
                return {"action":"reply","setting":True,
                        "text":"Circe's action planner returned an unreadable decision. No roll was made."}
            if question and plan.get("clarification") == "unrelated":
                return {"action": "reply", "setting": True, "_unrelated": True, "text": question}
            if question and plan.get("clarification") != "resolved" and plan.get("action") != "clarify":
                return {"action": "reply", "setting": True, "_clarification": True, "text": question}
            if question and plan.get("action") == "reply":
                evidence = plan.get("evidence")
                answer = data.get("_pending_answer", "")
                if (not isinstance(evidence, str) or len(evidence.strip()) < 4
                        or evidence.strip().casefold() not in answer.casefold()
                        or re.search(r"\b(?:locked|barred|blocked|broken|sheer|dangerous|guarded|jammed)\b", answer, re.I)):
                    return {"action":"reply","setting":True,"_clarification":True,"text":question}
        action = plan["action"]
        details = {"actor": data.get("actor"), "planner": planner, "available": statistics,
                   "statistic": plan.get("statistic"), "difficulty": plan.get("difficulty"), "dc": plan.get("dc"),
                   "client": data.get("clientVersion")}

        def explain(code, message):
            print("PF2e check:", json.dumps({**details, "decision": code}), flush=True)
            return {"action": "reply", "setting": True, "text": message}

        if approach == "diplomacy" and established_entry_requirement(text, scene):
            return {**explain("social_authority",
                "The established restriction still applies. What alternative would you propose?"), "_resolved": True}
        if action in ("drink", "status"):
            print(f"PF2e ignored unsupported classifier action: {action}", flush=True)
            return None
        if action == "clarify":
            blocker = plan.get("blocker")
            if blocker == "authority":
                evidence = plan.get("evidence", "")
                sources = [turn.get("gm", "") for turn in (scene or {}).get("history", [])[-2:]]
                sources.extend(value for npc in data.get("_npc_social", [])
                               for value in npc.get("grounding", {}).values())
                sources.extend(data.get("_world_procedure") or [])
                if isinstance(evidence, str) and 8 <= len(evidence.strip()) <= 200 and any(
                    evidence.strip().casefold() in source.casefold() for source in sources
                ):
                    return {**explain("social_authority",
                        "The established restriction still applies. What alternative would you propose?"), "_resolved": True}
            if blocker in ("unsupported", "opposed"):
                return explain("unsupported_action",
                    "This action needs an opposed check or another mechanic outside Phase 4A. "
                    "Which target are you acting against, and what outcome are you trying to achieve in Foundry?")
            prompt_question = plan.get("question")
            if (approach in SOCIAL_APPROACHES and PREREQUISITE_REQUEST.search(text)
                    and isinstance(prompt_question, str)
                    and re.search(r"\b(?:goal|trying to accomplish|objective)\b", prompt_question, re.I)):
                prompt_question = None
            question = player_question(prompt_question, approach)
            return {**explain("clarification_required", question), "_clarification": True}
        if action == "check":
            statistic = statistic_slug(plan.get("statistic"))
            item_attempt = ITEM_ACTIVATION.fullmatch(attempt)
            if statistic == "medicine" and item_attempt and CONSUMABLE_KIND.search(item_attempt["item"]):
                return explain("wrong_mechanic_for_consumable", "Consumable activation uses the native Foundry item. No Medicine check was made.")
            if approach and (not statistic or statistic in SOCIAL_APPROACHES):
                statistic = approach
            elif statistic in ("deception", "intimidation"):
                return explain("social_approach_unconfirmed",
                    "What do you say or offer to get the response you want?")
            visibility = plan.get("visibility")
            dc = simple_dc(plan)
            ruling = None
            if data.get("_rule_adjudication"):
                native_rule = ("climb" if not plan.get("rule") and climb and climb["action"] == "check"
                               and statistic == "athletics" else None)
                ruling = resolve_check(plan, data, statistic, data.get("character"), native_rule=native_rule)
                visibility, dc = ruling.visibility, ruling.dc
            actor_uuid = data.get("actor_uuid")
            if data.get("skillChecks") is not True or not isinstance(actor_uuid, str) or not actor_uuid.strip():
                return explain("missing_client_contract",
                    "This action needs a check. Reload the current Circe Foundry module and rebind the player character. No roll was made.")
            if not statistic:
                return explain("planner_invalid_statistic",
                    "Circe's action planner did not identify a usable skill for that attempt. No roll was made.")
            if statistic not in statistics:
                return explain("missing_statistic",
                    f"Foundry did not supply {statistic or 'the requested skill'} for the bound character. "
                    "Is the intended player character bound in Foundry? No roll was made.")
            if ruling and ruling.blocker:
                return {**explain("adjudication_required", ruling.blocker),
                        "_adjudication_blocker": ruling.blocker}
            if dc is None:
                if statistic in SOCIAL_APPROACHES:
                    return {**explain("planner_invalid_dc",
                        "What reason or concession are you offering? No roll was made."),
                            "_clarification": True}
                return {**explain("planner_invalid_dc",
                    "What feature makes the task difficult here, such as poor grip, a moving surface, or an obstruction? No roll was made."),
                        "_clarification": True}
            if visibility not in ("public", "secret"):
                return explain("planner_invalid_visibility", "Circe's action planner did not specify roll visibility. No roll was made.")
            reason = plan.get("reason")
            print("PF2e check:", json.dumps({**details, "decision": "offered", "resolved_statistic": statistic, "resolved_dc": dc}), flush=True)
            check = {"statistic": statistic, "dc": dc, "visibility": visibility,
                     "reason": reason[:180] if isinstance(reason, str) else ""}
            for key in ("target", "approach"):
                phrase = plan.get(key)
                if isinstance(phrase, str) and phrase.strip() and phrase.strip().casefold() in text.casefold():
                    check[key] = phrase.strip()[:120]
            if planner == "climb" or (structured and statistic == "athletics" and climb and climb["action"] == "check"):
                check["roll_option"] = "action:climb"
            if ruling:
                check["dc_basis"] = ruling.basis
                if ruling.roll_option:
                    check["roll_option"] = ruling.roll_option
                if ruling.native_target:
                    check["native_target"] = ruling.native_target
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
