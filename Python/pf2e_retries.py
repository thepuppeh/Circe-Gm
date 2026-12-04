# SPDX-License-Identifier: AGPL-3.0-only
"""Persistent adjudication of repeated PF2e checks."""
import json
import re


SCHEMA = """
CREATE TABLE IF NOT EXISTS pf2e_check_history (
    id INTEGER PRIMARY KEY,
    token TEXT NOT NULL UNIQUE,
    campaign TEXT NOT NULL,
    actor TEXT NOT NULL,
    location TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    approach TEXT NOT NULL,
    circumstances TEXT NOT NULL,
    degree TEXT NOT NULL,
    visibility TEXT NOT NULL,
    actions_spent INTEGER NOT NULL,
    attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS pf2e_check_scope
ON pf2e_check_history(campaign, actor, location, action, target, id DESC);
CREATE TABLE IF NOT EXISTS pf2e_resolved_falls (
    token TEXT PRIMARY KEY REFERENCES pf2e_check_history(token)
);
"""

SURFACE = re.compile(r"\b(wall|tree|rope|ladder|stairs?|steps?|slope|rigging|cliff|ceiling|rock|"
                     r"fence|building|tower|ledge|surface)\b", re.I)
GEAR = re.compile(r"\b(?:rope|grappling hook|climbing kit|climbing gear)\b", re.I)
EXPLORATION_RETRY_SECONDS = 6
ARTICLES = re.compile(r"^(?:(?:the|a|an|this|that|same|nearby) )+")
ACTIVITIES = {
    "athletics": {"force-open": r"force (?:open\b|.+?\bopen\b)|pry\b", "swim": r"swim\b"},
    "perception": {"search": r"(?:search|inspect|examine|look for|look through)\b",
                   "sense-motive": r"(?:sense (?:their |his |her )?motives?|read (?:their |his |her )?intentions?)\b"},
    "diplomacy": {"make-an-impression": r"(?:impress|make an impression)\b",
                  "request": r"(?:ask|request|persuade|convince|negotiate|appeal)\b"},
    "deception": {"lie": r"(?:lie|bluff|deceive|fabricate)\b", "impersonate": r"(?:impersonate|pretend to be)\b"},
    "intimidation": {"coerce": r"(?:threaten|coerce|intimidate)\b", "demoralize": r"demoralize\b"},
}
FIRST_PERSON = re.compile(r"^\s*(?:i|we)\s+(?:(?:attempt|try|start|begin) to\s+)?", re.I)


def words(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def check_context(data, scene, plan):
    text = data["text"]
    statistic = plan["statistic"]
    action = "climb" if plan.get("roll_option") == "action:climb" else statistic
    intent = FIRST_PERSON.sub("", text, count=1)
    if action != "climb" and intent != text:
        action = next((name for name, pattern in ACTIVITIES.get(statistic, {}).items()
                       if re.match(pattern, intent, re.I)), action)
    location = words((scene or {}).get("location") or "")
    target = ARTICLES.sub("", words(plan.get("target", "")))
    approach = words(plan.get("approach", ""))
    inventory = (data.get("character") or {}).get("inventory", [])
    equipment = sorted({words(item["name"]) for item in inventory
                        if isinstance(item, dict) and isinstance(item.get("name"), str)
                        and type(item.get("quantity")) in (int, float)
                        and item["quantity"] > 0 and GEAR.search(item["name"])})
    if action == "climb":
        surface = SURFACE.search(text)
        target = surface[0].lower() if surface else target
        method = re.search(r"\b(?:using|with|via)\s+(?:my |the |a )?([^.?!]+)", text, re.I)
        tool = GEAR.search(method[1]) if method else None
        if tool and any(words(tool[0]) in item for item in equipment):
            approach = words(tool[0])
        elif method:
            approach = words(method[1])[:120]
        else:
            approach = "handholds"
    elif statistic in ("diplomacy", "deception", "intimidation"):
        names = (scene or {}).get("actors", [])
        ids = (scene or {}).get("actor_ids", [])
        for npc, entity_id in zip(names, ids):
            if words(npc) == target or (not target and f" {words(npc)} " in f" {words(text)} "):
                target = f"npc:{entity_id}"
                location = ""
                break
        if target in {"", "him", "her", "them", "you"} and len((scene or {}).get("conversation", [])) == 1:
            target = words(scene["conversation"][0])
            if scene["conversation"][0] in names:
                target = f"npc:{ids[names.index(scene['conversation'][0])]}"
                location = ""
    return {"location": location, "action": action, "target": target or "unspecified",
            "approach": approach, "circumstances": {"combat": data.get("inCombat") is True,
            "equipment": equipment, "dc": plan["dc"], "statistic": statistic, "intent": words(text)}}


class CheckHistory:
    def __init__(self, connect):
        self.connect = connect
        with connect() as db:
            db.executescript(SCHEMA)

    def assess(self, campaign, actor, context):
        scope = (campaign, actor, context["location"], context["action"], context["target"])
        with self.connect() as db:
            previous = db.execute("""
                SELECT degree,visibility,approach,circumstances,
                       token IN (SELECT token FROM pf2e_resolved_falls) AS fall_resolved
                FROM pf2e_check_history
                WHERE campaign=? AND actor=? AND location=? AND action=? AND target=?
                ORDER BY id DESC LIMIT 1
            """, scope).fetchone()
        if not previous:
            return None, {}
        if previous["degree"] in ("success", "critical success") and previous["visibility"] != "secret":
            prior = json.loads(previous["circumstances"])
            social = context["circumstances"].get("statistic") in {"diplomacy", "deception", "intimidation"}
            if social and (context["action"] == "make-an-impression" or
                           (prior.get("intent") and prior["intent"] == context["circumstances"].get("intent"))):
                return "That social attempt has already been resolved. What new goal or circumstances would justify another check?", {}
            return None, {}
        if previous["visibility"] == "secret":
            return "Reassess the situation before repeating the same check. What has changed about the target or circumstances?", {}
        if context["action"] == "climb" and (previous["degree"] != "critical failure" or previous["fall_resolved"]):
            if context["circumstances"]["combat"]:
                return "Resolve the next Climb action in Foundry so the encounter action cost is applied.", {}
            circumstances = json.loads(previous["circumstances"])
            method = context["approach"]
            changed = method != previous["approach"] and GEAR.fullmatch(method) and any(
                method in item for item in context["circumstances"]["equipment"])
            return None, {"retry_seconds": EXPLORATION_RETRY_SECONDS,
                          "dc": context["circumstances"]["dc"] if changed else circumstances["dc"]}
        if context["action"] == "climb" and previous["visibility"] == "public":
            return "Resolve the fall and any resulting conditions in Foundry before continuing this climb.", {}
        return "Reassess the situation before rolling for the same goal. What has changed about the target or circumstances?", {}

    def record(self, token, campaign, actor, context, plan):
        with self.connect() as db:
            db.execute("""
                INSERT INTO pf2e_check_history
                (token,campaign,actor,location,action,target,approach,circumstances,degree,visibility,actions_spent)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (token, campaign, actor, context["location"], context["action"], context["target"],
                  context["approach"], json.dumps(context["circumstances"], sort_keys=True),
                  plan["degree"], plan["visibility"], int(context["action"] == "climb")))

    def resolve_fall(self, campaign, actor, scene):
        location = words((scene or {}).get("location") or "")
        with self.connect() as db:
            return db.execute("""
                INSERT OR IGNORE INTO pf2e_resolved_falls(token)
                SELECT token FROM (
                    SELECT token,degree,visibility FROM pf2e_check_history
                    WHERE campaign=? AND actor=? AND location=? AND action='climb'
                    ORDER BY id DESC LIMIT 1
                ) WHERE degree='critical failure' AND visibility='public'
            """, (campaign, actor, location)).rowcount == 1
