# SPDX-License-Identifier: AGPL-3.0-only
"""Short-lived handoffs between the narrator and the bound Foundry actor."""
import re
import secrets
import time
from threading import Lock


SIMPLE_DCS = {"untrained": 10, "trained": 15, "expert": 20, "master": 30, "legendary": 40}
DEGREES = ("critical failure", "failure", "success", "critical success")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
STATISTIC_ALIASES = dict(zip(
    "acr arc ath cra dec dip itm med nat occ prf rel soc ste sur thi prc per".split(),
    ("acrobatics", "arcana", "athletics", "crafting", "deception", "diplomacy", "intimidation",
     "medicine", "nature", "occultism", "performance", "religion", "society", "stealth",
     "survival", "thievery", "perception", "perception"),
))
CLIMB_INTENT = re.compile(
    r"^\s*(?:i|we)\s+(?:(?:attempt|try|start|begin) to\s+)?(?:climb|scale)\b(?:\s+(.*))?", re.I | re.S
)
BARE_RETRY = re.compile(
    r"^\s*(?:(?:i|we)\s+|can i\s+)?(?:retry|reroll|re-roll|try again|roll again|try it again)"
    r"(?:\s+(?:the|that|this)\s+(?:check|roll|climb))?[.!?]*\s*$", re.I
)
MECHANICAL_CLAIM = re.compile(
    r"\b(?:\d+\s*)?d\s*(?:4|6|8|10|12|20|100)\b|"
    r"\broll(?:ed|s)?\s+(?:a\s+|an\s+|of\s+)?(?:natural\s+)?(?:\d+|"
    r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\b|"
    r"\b(?:dc|modifier)\s*[\"']?\s*[:=]?\s*[+-]?\d+\b|\bcritical (?:success|failure)\b|"
    r"\bverified foundry\b|\b(?:skill|perception|athletics|thievery|stealth) check\b|"
    r"(?<!\w)[+-]\d+\s+(?:(?:circumstance|status|item)\s+)?(?:bonus|penalty)\b", re.I
)


def basic_degree(die, total, dc):
    margin = total - dc
    degree = 3 if margin >= 10 else 2 if margin >= 0 else 0 if margin <= -10 else 1
    return DEGREES[max(0, min(3, degree + (die == 20) - (die == 1)))]


SOCIAL_APPROACHES = {
    "diplomacy": r"persuade|convince|negotiate|appeal|reassure|reason with|(?:politely|respectfully)\s+ask",
    "deception": r"lie(?!\s+(?:down|back|flat|still|low|in|on|beside|under)\b)|bluff|deceive|pretend|fabricate",
    "intimidation": r"threaten|intimidate|coerce",
}


def social_intent(text):
    for statistic, verbs in SOCIAL_APPROACHES.items():
        if re.match(rf"^\s*(?:i|we)\s+(?:(?:try|attempt) to\s+)?(?:{verbs})\b", text, re.I):
            return statistic
    return None


def checked_narration(verified):
    """Describe the verified consequence without adding any player or NPC behavior."""
    statistic = verified["statistic"]
    degree = DEGREES.index(verified["degree"])
    if verified["visibility"] == "secret":
        return "Nothing further is apparent from the attempt."
    if verified.get("roll_option") == "action:climb":
        return (
            "The surface offers no secure purchase, and the fall interrupts the climb. Resolve the fall in Foundry before continuing.",
            "The holds give too little purchase for the climb to make headway.",
            "The holds offer enough purchase for the climb to make headway.",
            "The holds offer firm purchase, and the climb goes smoothly.",
        )[degree]
    consequences = {
        "diplomacy": ("The request is firmly refused and further pressure would strain the exchange.",
                      "The request meets resistance.", "The request gains a hearing.",
                      "The appeal makes a strong impression. The decision still rests with the listener."),
        "deception": ("The account draws immediate suspicion.", "The account leaves doubts unanswered.",
                      "The account holds up under scrutiny.", "The account sounds convincing and draws little scrutiny."),
        "intimidation": ("The pressure backfires and hardens the response.", "The warning fails to secure compliance.",
                         "The warning carries weight.", "The warning makes a strong impression without deciding the response."),
    }
    return consequences.get(statistic, ("The attempt goes badly and makes no progress.",
                                        "The obstacle still stands in the way.",
                                        "The immediate obstacle gives way.",
                                        "The attempt goes smoothly and makes clear progress."))[degree]


def narration_constraint(verified):
    if verified["visibility"] == "secret":
        return ("This is an observation-only response. The outcome is intentionally withheld. Describe only "
                "what was already apparent. Reveal no new clue and do not imply success, failure, or a check.")
    consequence = checked_narration(verified)
    return (f"Binding verified {verified['statistic']} outcome: {verified['degree']}. "
            f"Required meaning: {consequence} Express it in fresh in-world prose. "
            "A social outcome affects the immediate reception only. Do not promise cooperation, access, or a new favor. "
            "All existing requirements and the NPC's authority, loyalties, and boundaries still apply.")


def check_statistics(data):
    sheet = data.get("character")
    if not isinstance(sheet, dict) or sheet.get("type") != "character":
        return []
    skills = sheet.get("skills")
    fields = dict(skills) if isinstance(skills, dict) else {}
    if isinstance(sheet.get("perception"), dict):
        fields["perception"] = sheet["perception"]
    return sorted({statistic_slug(item.get("slug") or key)
                   for key, item in fields.items() if isinstance(item, dict)
                   and type(item.get("mod")) in (int, float) and statistic_slug(item.get("slug") or key)})


def statistic_slug(value):
    if not isinstance(value, str):
        return ""
    slug = re.sub(r"[\s_]+", "-", value.strip().casefold())
    return STATISTIC_ALIASES.get(slug, slug) if SLUG.fullmatch(slug) else ""


def simple_dc(plan):
    tier = plan.get("difficulty")
    if isinstance(tier, str):
        tier = re.sub(r"^simple[- ]+", "", tier.strip().casefold())
        tier = {"easy": "untrained", "standard": "trained", "hard": "expert"}.get(tier, tier)
        if tier in SIMPLE_DCS:
            return SIMPLE_DCS[tier]
    dc = plan.get("dc")
    return dc if type(dc) is int and dc in SIMPLE_DCS.values() else None


def climb_plan(text, scene=None):
    """Resolve straightforward Climb intent without asking for mechanics."""
    action = CLIMB_INTENT.match(text)
    if not action:
        return None
    target = action[1] or ""
    original, _, answers = target.partition("\nClarification supplied: ")
    surface = r"\b(?:wall|tree|rope|ladder|stairs?|steps?|slope|rigging|cliff|ceiling|rock|fence|building|tower|ledge|surface)\b"
    latest = answers.rsplit("\n", 1)[-1]
    if answers and (re.search(r"^\s*(?:i|we)\s+(?!mean\b|use\b|have\b|answer\b|"
                              r"can (?:grip|reach|see)\b|am using\b)", latest, re.I)
                    or not (re.search(surface, latest, re.I) or re.search(
                        r"\b(?:holds?|handholds?|footholds?|stones?|anchor|hooks?|climbing (?:kit|gear)|rough|slippery|smooth)\b",
                        latest, re.I))):
        return {"action":"unrelated"}
    if not re.search(r"\b(?:wall|tree|rope|ladder|stairs?|steps?|slope|rigging|cliff|ceiling|rock|"
                     r"fence|building|tower|ledge|surface)\b", target, re.I):
        return {"action": "clarify", "question": "What are you trying to climb, and what can you grip or stand on?"}
    history = " ".join(row.get("gm", "") for row in (scene or {}).get("history", [])[-2:])
    secured_rope = bool(re.search(r"\b(?:anchored|secured|fixed) rope\b[^.!?]{0,80}\b(?:wall|overhang|ceiling|surface)\b", history, re.I)
                        and not re.search(r"\b(?:no|not|never|if|might|could)\b", history, re.I)
                        and re.search(r"\b(?:using|use|with|grip)\s+(?:the |that |my )?(?:anchored |secured |fixed )?rope\b",
                                      answers, re.I))
    smooth = bool(re.search(r"\b(?:smooth|sheer)\b.{0,30}\b(?:glass|metal|surface|wall)\b", target, re.I))
    overhang = bool(re.search(r"\b(?:ceiling|overhang)\b", target, re.I))
    if smooth and not secured_rope:
        return {"action": "clarify", "question": "What will you grip on the smooth surface, or are you using climbing gear?"}
    if overhang and not secured_rope:
        return {"action": "clarify", "question": "What handholds or climbing gear are available on the overhang?"}
    obstacle = re.search(surface, original)
    if not obstacle:
        for answer in reversed(answers.splitlines()):
            nearby = re.search(r"\b(?:there (?:is|are)|nearby|beside the)\b", answer, re.I)
            identified = re.search(r"^\s*(?:i mean|it is|it's)\b", answer, re.I)
            obstacle = re.search(surface, answer) if not nearby or identified else None
            if obstacle:
                break
    if not obstacle:
        return {"action":"clarify","question":"Which surface are you actually climbing?"}
    if obstacle and re.fullmatch(r"ladder|stairs?|steps?", obstacle[0], re.I) and not re.search(
        r"\b(?:broken|unstable|slippery|crumbling|dangerous|slick|missing)\b", target, re.I
    ):
        return {"action": "reply"}
    if smooth or overhang or re.search(r"\b(?:stone wall|rock wall|cliff|crumbling|slippery|slick|small handholds)\b", target, re.I):
        tier, reason = "expert", "The wall or incline has limited holds or a difficult surface."
    else:
        tier, reason = "trained", "This is an uncertain climb. The bridge uses a standard simple DC unless the scene establishes a harder surface."
    visibility = "secret" if re.search(r"\b(?:secret|blind|hidden)\s+(?:athletics\s+|skill\s+)?(?:check|roll)\b",
                                       target, re.I) else "public"
    return {"action": "check", "statistic": "athletics", "difficulty": tier, "visibility": visibility, "reason": reason}


class CheckHandoffs:
    def __init__(self):
        self.pending = {}
        self.lock = Lock()

    def offer(self, data, plan):
        with self.lock:
            now = time.monotonic()
            self.pending = {token: pending for token, pending in self.pending.items() if pending[0] > now}
            if len(self.pending) >= 64:
                raise ValueError("Too many pending skill checks.")
            if "_check_context" in data and any(
                previous.get("actor_uuid") == data.get("actor_uuid")
                and previous.get("campaign") == data.get("campaign")
                for _, previous, _ in self.pending.values()
            ):
                return {"action": "reply", "setting": True,
                        "text": "Finish or cancel the pending check before requesting another one."}
            token = secrets.token_hex(16)
            self.pending[token] = (now + 180, data, plan)
        return {"action": "check", "check_id": token, "check": plan}

    def finish(self, payload):
        with self.lock:
            return self._finish(payload)

    def _finish(self, payload):
        token = payload.get("check_id")
        pending = self.pending.get(token) if isinstance(token, str) else None
        if not pending or pending[0] <= time.monotonic():
            raise ValueError("This check is no longer pending.")
        _, initial, plan = pending
        if (payload.get("campaign") != initial.get("campaign")
                or payload.get("actor_uuid") != initial.get("actor_uuid")):
            raise ValueError("The check belongs to another actor or campaign.")
        if payload.get("cancelled") is True:
            del self.pending[token]
            return initial, None
        result = payload.get("result")
        if not isinstance(result, dict):
            raise ValueError("Foundry did not return a skill check result.")
        die, modifier, total = (result.get(key) for key in ("die", "modifier", "total"))
        if (any(type(value) is not int for value in (die, modifier, total)) or not 1 <= die <= 20
                or not -100 <= modifier <= 100 or total != die + modifier
                or result.get("statistic") != plan["statistic"] or result.get("dc") != plan["dc"]
                or result.get("degree") not in DEGREES or result.get("source") not in ("native", "basic")
                or (result["source"] == "basic" and result["degree"] != basic_degree(die, total, plan["dc"]))):
            raise ValueError("Foundry returned an incomplete or inconsistent skill check.")
        del self.pending[token]
        verified = {**plan, "die": die, "modifier": modifier, "total": total, "degree": result["degree"]}
        return {**initial, "character": payload.get("character", initial.get("character"))}, verified
