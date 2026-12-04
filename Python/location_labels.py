# SPDX-License-Identifier: AGPL-3.0-only
"""Normalize grounded scene labels without discarding nested place names."""
import re


MAX_LOCATION_LABEL = 180
ARTICLE = re.compile(r"^(?:the|an?)\s+", re.I)
FRAGMENT = re.compile(
    r"(?:here|there|inside|outside|upstairs|downstairs|somewhere|elsewhere|away|"
    r"homeward|back|first|second|third|fourth|fifth|next|last|ahead|behind|"
    r"next door|one by one|single file|the|a|an|it|them|this|that|north|south|east|west)", re.I
)
CLAUSE = re.compile(
    r"\s+(?:where|when|while|as|with|before|to find)\b|"
    r"\s+and\s+(?:(?:you|the party)\s+|(?:see|find|hear|walk|look|greet|stop)\b)|"
    r",(?!\s*(?:on|in|inside|within|at|of)\b)\s*", re.I
)


def location_label(value):
    """Keep place phrases intact and discard order, manner, and deictic fragments."""
    if not isinstance(value, str):
        return ""
    label = " ".join(value.split()).strip(" .,!?:;")
    core = ARTICLE.sub("", label)
    if (not core or len(label) > MAX_LOCATION_LABEL or FRAGMENT.fullmatch(core)
            or not any(character.isalpha() for character in core)):
        return ""
    return label


def location_phrase(value):
    """Take a noun phrase from an arrival clause, preserving locative qualifiers."""
    candidate = CLAUSE.split(value, maxsplit=1)[0].strip()
    candidate = re.sub(r"(?<=\S)\s+(?:first|next|last|together|one by one|in single file)$", "", candidate, flags=re.I)
    return location_label(candidate)


def grounded_label(value, quote):
    """Expand a copied short label when its evidence gives a fuller place phrase."""
    label = location_label(value)
    if not label:
        return ""
    match = re.search(r"(?<!\w)" + re.escape(ARTICLE.sub("", label)) + r"(?!\w)", quote, re.I)
    if not match:
        return label
    if re.fullmatch(r"room|suite|floor|street|district|inn|building|village|town|city", ARTICLE.sub("", label), re.I):
        modifier = re.search(r"\b(?:the|an?)\s+((?:[\w'-]+\s+){1,3})$", quote[:match.start()], re.I)
        if modifier:
            label = (label[:ARTICLE.match(label).end()] if ARTICLE.match(label) else "") + modifier[1] + ARTICLE.sub("", label)
    qualifier = re.match(r"(?:,\s*|\s+)(?:on|in|inside|within|of|at)\s+([^.;!?]+)", quote[match.end():], re.I)
    if qualifier:
        expanded = location_phrase(label + qualifier[0])
        if expanded:
            return expanded
    return label
