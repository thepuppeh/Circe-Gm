# SPDX-License-Identifier: AGPL-3.0-only
"""Persistent visual profiles and constrained artwork preferences."""
import json
import re
from scene_protocol import SPEECH


CHOICES = {
    "coverage": ("modest", "standard", "artistic adult nudity"),
    "pose": ("neutral", "dynamic", "suggestive"),
    "realism": ("stylized", "painted", "realistic"),
    "detail": ("simple", "standard", "high"),
}
DEFAULTS = {"coverage": "modest", "pose": "neutral", "realism": "painted",
            "detail": "standard", "consistency": True, "positive": "", "negative": ""}
VISUAL_KEYS = set("""ancestry race species heritage age physique build height face facial_features
    skin skin_color skin_colour complexion hair hair_color eyes eye_color fur_color scale_color feather_color
    ears horns tail wings scars markings appearance description physical_description distinguishing_features
    clothing outfit armor occupation profession equipment culture cultural_background gender""".split())
ADULT = re.compile(r"(?:(?:confirmed )?adult(?: \d{1,4}(?: years? old)?)?|middle[- ]aged adult|elderly adult)", re.I)
YOUNG = re.compile(r"\b(?:child|minor|underage|teen\w*|adolescent|juvenile|youth|juvenescence|"
                   r"young[- ]looking|schoolgirl|schoolboy|prepubescent)\b", re.I)
RESTRICTED = re.compile(r"\b(?:nud\w*|naked\w*|uncloth\w*|topless|bottomless|undress\w*|"
                        r"bare[- ](?:breast\w*|body)|undraped|(?:no|without) (?:clothes|clothing)|"
                        r"nsfw|explicit|porn\w*|sex|sexual\w*|genital\w*|fetish\w*)\b", re.I)
IDENTITY = VISUAL_KEYS - {"occupation", "profession", "equipment", "culture", "cultural_background", "age", "gender"}
UNSPECIFIED = {"unknown", "unspecified", "none", "n/a", "fantasy person", "natural fantasy portrait", "person"}
ANCESTRIES = (r"half[- ]orcs?|half[- ]el(?:f|ves)|orc|elf|dwarf|human|halfling|gnome|goblin|"
              r"hobgoblin|kobold|leshy|catfolk|ratfolk|tengu|kitsune|automaton|fetchling|gnoll|kholo|"
              r"lizardfolk|tiefling|aasimar|nephilim|skeleton|sprite|grippli|tripkee|dromaar|aiuvarin")
DETAILS = (
    ("ancestry", rf"\b(?:{ANCESTRIES})\b"),
    ("height", r"\b(?:tall|short[- ]statured|towering)\b"),
    ("build", r"\b(?:beefy|muscular|stocky|slender|lithe|broad[- ]shouldered|broad shoulders|lanky)\b"),
    ("eyes", r"\b(?:one good eye|(?:blue|green|brown|amber|grey|gray|golden|red) eyes)\b"),
    ("markings", r"\b(?:eye[- ]patch|eyepatch|facial scars?|scarred face|tattooed forearms)\b"),
    ("hair", r"\b(?:grey|gray|black|white|brown|blond|blonde|red|silver|salt-and-pepper) (?:hair|braids?|curls?)\b"),
    ("clothing", r"\b(?:weathered coat|leather apron|dark tunic|linen robe|blue cloak)\b"),
)
ROLE = re.compile(rf"\b(?:(?:city|dockside|night)\s+)?(?:guard|innkeeper|sailor|merchant|blacksmith|captain|watchman)\b", re.I)
INTRO_NAME = re.compile(r"\b(?:name['’]s|my name is|call me|i am|i['’]m)\s+([^,.;!?]+)", re.I)
UNCERTAIN = re.compile(r"\b(?:if|might|would|rumou?r|pretends?|disguised|claims?|looks like|seems to be)\b", re.I)


def has_identity(facts):
    return any(key in IDENTITY and str(value).strip().casefold() not in UNSPECIFIED | {""}
               and not RESTRICTED.search(str(value)) for key, value in facts.items())


def inferred_outfit(facts):
    occupation = " ".join(str(facts.get(key, "")) for key in ("occupation", "profession")).casefold()
    if not occupation:
        return ""
    roles = {
        "guard": ("practical fantasy watch uniform", "a watch belt and duty gear"),
        "blacksmith": ("protective leather work apron", "smithing tools"),
        "innkeeper": ("practical tavern workwear", "a service apron or cloth"),
        "sailor": ("hard-wearing seafaring work clothes", "a rope belt and seafaring gear"),
        "herbalist": ("practical field clothes", "an herb satchel"),
    }
    clothes, equipment = next((values for role, values in roles.items() if re.search(r"\b" + role + r"\b", occupation)),
                              ("fantasy workwear suited to the occupation", "occupation-appropriate tools"))
    details = []
    if not any(facts.get(key) for key in ("clothing", "outfit", "armor")) and not re.search(
        r"\b(?:wears?|clad|shirt|cloak|robe|coat|tunic|vest|breeches|apron|armou?r)\b",
        str(facts.get("appearance", "")), re.I
    ):
        culture = facts.get("culture") or facts.get("cultural_background")
        details.append(clothes + (f" with style appropriate to {culture}" if culture else ""))
    if not facts.get("equipment"):
        details.append(equipment)
    return ", ".join(details)


def visible_details(text):
    return {key: match[0] for key, pattern in DETAILS if (match := re.search(pattern, text, re.I))}


def transcript_details(gm, labels):
    """Use naming-linked stage directions and directly attributed description."""
    names = {label.casefold() for label in labels}
    aliases = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
    result = {}
    prose = SPEECH.sub(lambda quote: " " * len(quote[0]), gm)
    for quote in SPEECH.finditer(gm):
        found = INTRO_NAME.search(quote[0][1:-1])
        if not found or found[1].strip().casefold() not in names:
            continue
        lead = prose[:quote.start()].rstrip().rsplit("\n\n", 1)[-1][-360:]
        # A specific role starts the turn's speaker block, followed only by
        # that speaker's pronouns up to the introduction.
        sentences = re.split(r"(?<=[.!?])\s+", lead)
        actor = next((i for i in range(len(sentences)-1, -1, -1)
                      if re.match(r"^(?:the|an?)\s+", sentences[i], re.I) and ROLE.search(sentences[i])
                      and all(re.match(r"^(?:he|she|they|his|her|their)\b", rest, re.I) for rest in sentences[i+1:])), None)
        if actor is None:
            continue
        block = " ".join(sentences[actor:])
        if UNCERTAIN.search(block):
            continue
        following = re.match(r"\s*((?:he|she|they|his|her|their)\b[^.!?\n]*)", prose[quote.end():], re.I)
        if following and not UNCERTAIN.search(following[1]):
            block += " " + following[1]
        observed = visible_details(block)
        actor_description = re.split(r"\b(?:pauses?|looks?|turns?|leans?|glances?|speaks?|"
                                     r"says?|nods?|smiles?|watches?|steps?|stands?)\b",
                                     sentences[actor], maxsplit=1, flags=re.I)[0]
        if "ancestry" in observed and not re.search(rf"\b(?:{ANCESTRIES})\b", actor_description, re.I):
            observed.pop("ancestry")
        result.update(observed)
        role = ROLE.search(block)
        if role:
            result["occupation"] = role[0]
        if re.search(r"\b(?:he|his)\b", block, re.I):
            result["gender"] = "male"
        elif re.search(r"\b(?:she|her)\b", block, re.I):
            result["gender"] = "female"
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", prose):
        attributed = re.match(r"\s*(?:" + aliases + r")(?:['’]s)?\b\s+(.*)", sentence, re.I)
        if attributed and re.match(r"(?:(?:is|was|wears|has|stands|sports)\b|(?:hair|eyes|skin|face)\b)", attributed[1], re.I) and not UNCERTAIN.search(sentence):
            observed = visible_details(attributed[1])
            if not re.match(rf"(?:is|was)\s+(?:(?:an?|the)\s+)?(?:{ANCESTRIES})\b", attributed[1], re.I):
                observed.pop("ancestry", None)
            for key, value in observed.items():
                result.setdefault(key, value)
    return result


def settings(values, *, strict=False):
    if not isinstance(values, dict):
        if strict:
            raise ValueError("Artwork preferences must be a JSON object.")
        return {}
    result = {}
    for key, value in values.items():
        if key in CHOICES and isinstance(value, str) and value in CHOICES[key]:
            result[key] = value
        elif key == "consistency" and type(value) is bool:
            result[key] = value
        elif key in ("positive", "negative") and isinstance(value, str) and len(value) <= 600:
            if not RESTRICTED.search(value) and not YOUNG.search(value):
                result[key] = value.strip()
            elif strict:
                raise ValueError("Use the coverage setting for artistic adult nudity. Prompt edits must describe visual details or style.")
        elif strict:
            raise ValueError(f"Unknown or invalid artwork preference: {key}")
    return result


def appearance(values):
    if not isinstance(values, dict) or any(
        key not in VISUAL_KEYS or not isinstance(value, str) or len(value) > 250 for key, value in values.items()
    ):
        raise ValueError("Appearance overrides must use supported visual fact keys and short text values.")
    if any(RESTRICTED.search(value) for value in values.values()):
        raise ValueError("Use coverage settings for clothing coverage.")
    return {key: value.strip() for key, value in values.items() if value.strip()}


def is_confirmed_adult(facts):
    age = str(facts.get("age", "")).strip()
    visual = " ".join(str(facts.get(key, "")) for key in ("appearance", "description", "physical_description", "age"))
    years = re.search(r"\d+", age)
    return bool(ADULT.fullmatch(age) and (years is None or int(years[0]) >= 18) and not YOUNG.search(visual))


def get_profile(db, key):
    row = db.execute("SELECT facts,appearance,settings,locked FROM portrait_profiles WHERE campaign=? AND subject=?", key).fetchone()
    if not row:
        return {}, {}, {}, False
    return *(json.loads(row[name]) for name in ("facts", "appearance", "settings")), bool(row["locked"])


def profile_settings(db, key, values, overrides):
    db.execute("""
        INSERT INTO portrait_profiles(campaign,subject,settings,appearance) VALUES(?,?,?,?)
        ON CONFLICT(campaign,subject) DO UPDATE SET settings=excluded.settings,appearance=excluded.appearance
    """, (*key, json.dumps(values), json.dumps(overrides)))


def visual_profile(db, key, facts, defaults, recovered=None):
    previous, overrides, personal, _ = get_profile(db, key)
    preferences = {**DEFAULTS, **settings(defaults), **personal}
    known = {key: value for key, value in facts.items() if key in VISUAL_KEYS and value}
    recovered = recovered or {}
    stable = {**recovered, **(previous if preferences["consistency"] else {}), **known}
    if key:
        db.execute("""
            INSERT INTO portrait_profiles(campaign,subject,facts) VALUES(?,?,?)
            ON CONFLICT(campaign,subject) DO UPDATE SET facts=excluded.facts
        """, (*key, json.dumps({**recovered, **previous, **known})))
    adult = is_confirmed_adult(facts) and not YOUNG.search(
        " ".join(overrides.values()) + " " + " ".join(str(stable.get(k, "")) for k in ("age", "appearance", "description"))
    )
    if "age" in overrides:
        adult = adult and is_confirmed_adult(overrides)
    return {**stable, **overrides}, preferences, adult


class RenderPrompt(str):
    """Keep the text API compatible while carrying workflow options."""
    def __new__(cls, text, kind, negative, nude=False):
        prompt = super().__new__(cls, text)
        prompt.kind = kind
        prompt.negative = negative
        prompt.nude = nude
        return prompt


def styled_prompt(kind, base, prefs, adult, *, edit=""):
    custom = settings({"positive": edit}, strict=True)["positive"] if edit else ""
    npc = kind in {"individual", "scene"}
    nude = npc and adult and prefs["coverage"] == "artistic adult nudity" and prefs["pose"] != "suggestive"
    style = {"stylized": "stylized fantasy illustration", "painted": "semi-realistic fantasy painting",
             "realistic": "realistic illustrated proportions and lifelike textures"}[prefs["realism"]]
    detail = {"simple": "clean forms, simple details", "standard": "balanced detail",
              "high": "fine surface textures and high visual detail"}[prefs["detail"]]
    pose = "neutral museum figure-study pose" if nude else {
        "neutral": "natural neutral pose", "dynamic": "dynamic action pose",
        "suggestive": "flirtatious fully clothed pose" if adult else "natural neutral pose",
    }[prefs["pose"]]
    coverage = ("nonsexual artistic adult nudity, classical figure study" if nude else
                "fully clothed, modest coverage" if prefs["coverage"] != "standard" or not adult else "fully clothed")
    additions = [style, detail, prefs["positive"], custom]
    if npc:
        additions += [pose, coverage]
    elif kind == "species":
        base = base.replace(", neutral pose", "")
        additions.append("dynamic creature pose" if prefs["pose"] == "dynamic" else "natural creature pose")
    negative = ", ".join(filter(None, (prefs["negative"], "sexual activity, explicit content",
                                      "" if nude else "nudity, exposed intimate areas")))
    return RenderPrompt(", ".join(filter(None, [base, *additions])), kind, negative, nude)
