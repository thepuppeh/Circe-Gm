# SPDX-License-Identifier: AGPL-3.0-only
"""Split parenthesized chat from in-character actions before model routing."""
from difflib import SequenceMatcher
import re
from scene_protocol import SPEECH


COMMANDS = (
    "list loras", "list checkpoints", "load lora", "unload lora", "load checkpoint",
    "artwork status", "artwork priority", "artwork reference", "render status", "render again", "render",
    "portrait profile", "portrait versions", "portrait details", "portrait prompt", "portrait restore", "portrait lock", "portrait unlock",
    "auto art on", "auto art off", "auto art status", "memory status", "memory route", "memory retry", "retrieval status",
    "memory conflicts", "memory backups", "scene status", "scene repair", "pdf status", "pdf search",
    "lore status", "lore search", "character sheet", "character", "inventory", "history", "location", "sheet", "pdf",
    "recall", "rename npc", "merge npc", "hide npc", "restore npc", "cancel action", "models",
    "delete", "correct", "undo correction", "cancel that", "retry", "elaborate", "shorter", "market", "set settlement",
)


def split_message(text):
    """Return one RP turn and separately ordered OOC units."""
    # This legacy shorthand deliberately takes a subject outside its parentheses.
    if re.fullmatch(r"\(\s*history\s*\)\s+[^()]+", text, re.I):
        return "", [text]
    narrative, ooc = [], []
    start = depth = 0
    quoted = iter(SPEECH.finditer(text))
    quote = next(quoted, None)
    for index, character in enumerate(text):
        if quote and index >= quote.end():
            quote = next(quoted, None)
        if quote and quote.start() <= index < quote.end():
            continue
        if character == "(":
            if not depth:
                narrative.append(text[start:index].strip())
                start = index
            depth += 1
        elif character == ")" and depth:
            depth -= 1
            if not depth:
                ooc.append(text[start:index + 1])
                start = index + 1
    if depth:
        ooc.append(text[start:].strip())
    else:
        narrative.append(text[start:].strip())
    return " ".join(filter(None, narrative)), ooc


def quoted_roleplay(text):
    """Quoted dialogue outside OOC parentheses marks an in-character message."""
    narrative, _ = split_message(text)
    return bool(SPEECH.search(narrative))


def parenthesized_answer(part):
    """Reserve commands and questions for OOC during a clarification."""
    inner = part[1:-1].strip()
    explicit = re.fullmatch(r"answer\s+(.+)", inner, re.I)
    if explicit:
        return explicit[1]
    normalized = inner.casefold()
    if normalized.endswith("?") or re.match(r"(?:what|why|when|who|where|how|can|could|would|should)\b", normalized) or suggestion(part) or any(
        re.match(re.escape(command) + r"(?:\s|$)", normalized) for command in COMMANDS
    ) or re.match(r"(?:roll|status|fall resolved|retcon|model status|my inventory|my character|lewd)\b", normalized):
        return None
    if re.match(r"(?:a|an|the|it is|it's|there (?:is|are)|with|using|by|yes|no|i (?:mean|use|have)|my)\b", normalized):
        return inner
    if re.fullmatch(r"(?:[\w-]+\s+){0,4}(?:wall|surface|rope|handholds|ladder|stairs|key|lock|permit|gate|door)[.!]?", normalized):
        return inner
    return None


def suggestion(text):
    inner = text.strip().removeprefix("(").removesuffix(")").strip()
    if "?" in inner or re.match(r"^(?:what|when|where|why|how|who|can|could|does|do|is|are|should|please)\b", inner, re.I):
        return ""
    words = list(re.finditer(r"[^\s|]+", inner))
    best = (0.0, "")
    for command in COMMANDS:
        count = len(command.split())
        if count > len(words):
            continue
        prefix = " ".join(match[0].casefold() for match in words[:count])
        if prefix == command:
            continue
        similarity = SequenceMatcher(None, command, prefix).ratio()
        if similarity > best[0]:
            best = similarity, command + inner[words[count - 1].end():]
    return f"Did you mean ({best[1]})?" if best[0] >= 0.79 else ""
