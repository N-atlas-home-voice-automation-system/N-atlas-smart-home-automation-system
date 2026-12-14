"""Keyword parser used until N-ATLAS is connected. Same contract: parse(text) -> Command.

The vocabulary below is a STARTER list written without native review. The LLM
group's word lists should replace it, and native speakers must check it.
Text is normalised first (lowercase, diacritics stripped), so "ọkụ" matches "oku".
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Tuple

from .schemas import Command

# canonical -> {language: [phrases]}  (phrases must be written in normalised form)
INTENTS: Dict[str, Dict[str, List[str]]] = {
    "turn_off": {"yo": ["pa", "paa"], "ha": ["kashe"], "ig": ["gbanyuo"],
                 "en": ["turn off", "switch off", "off"]},
    "turn_on": {"yo": ["tan"], "ha": ["kunna"], "ig": ["gbanye"],
                "en": ["turn on", "switch on", "on"]},
    "set_level": {"yo": ["sanya", "seto"], "ha": ["saita", "sanya"], "ig": ["tinye", "seti"],
                  "en": ["set", "change", "adjust"]},
    "query_status": {"yo": ["ipo", "sayewo"], "ha": ["duba", "yanayin"], "ig": ["lelee", "onodu"],
                     "en": ["status", "check"]},
}
DEVICES = {
    "light": {"yo": ["ina"], "ha": ["fitila", "fitali", "haske"], "ig": ["oku", "bulb"],
              "en": ["light", "lights", "lamp"]},
    "fan": {"yo": ["afefe"], "ha": ["fanka"], "ig": ["ifufe"], "en": ["fan"]},
    "tv": {"yo": ["telifisonu"], "ha": ["talabijin"], "ig": ["telivishon"],
           "en": ["tv", "television"]},
    "gas_cooker": {"yo": ["gaasi", "adogun gaasi", "cooker"], "ha": ["risho", "gas cooker", "murhu"],
                   "ig": ["gas cooker", "ekwu gas"], "en": ["gas cooker", "cooker", "gas", "stove"]},
    "microwave": {"yo": ["maikiroweefu", "microwave"], "ha": ["microwave"],
                  "ig": ["microwave"], "en": ["microwave", "kitchen appliance", "appliance", "oven"]},
}
LOCATIONS = {
    "all": {
        "yo": ["gbogbo ile", "gbogbo yara", "ninu ile"],
        "ha": ["gaba daya gida", "duk dakuna", "cikin gida"],
        "ig": ["ulo niile", "ime ulo niile"],
        "en": ["in the house", "whole house", "entire house", "every room", "all rooms", "everywhere"],
    },
    "bedroom": {"yo": ["yara iwosun", "yara mi", "yara"], "ha": ["dakin kwana", "daki"],
                "ig": ["ulo ihe ndina", "ulo ndina"], "en": ["bedroom", "my room", "room"]},
    "living_room": {"yo": ["yara ibugbe", "yara ijoko"], "ha": ["falo", "dakin zama"],
                    "ig": ["ulo nnoko"], "en": ["living room", "lounge", "parlour", "parlor"]},
    "kitchen": {"yo": ["ibi idana", "ile idana", "idana"], "ha": ["kicin", "dakin girki"],
                "ig": ["ulo nri", "kichin"], "en": ["kitchen"]},
}
NUMBERS = {  # word -> (value, language)
    "one": (1, "en"), "two": (2, "en"), "three": (3, "en"), "four": (4, "en"), "five": (5, "en"),
    "kan": (1, "yo"), "meji": (2, "yo"), "meta": (3, "yo"), "merin": (4, "yo"), "marun": (5, "yo"),
    "daya": (1, "ha"), "biyu": (2, "ha"), "uku": (3, "ha"), "hudu": (4, "ha"), "biyar": (5, "ha"),
    "otu": (1, "ig"), "abuo": (2, "ig"), "ato": (3, "ig"), "ano": (4, "ig"), "ise": (5, "ig"),
}
MARKERS = {"yo": ["naa", "ninu"]}  # grammar words that only hint at a language

_EXTRA = str.maketrans({"ɗ": "d", "ɓ": "b", "ƙ": "k", "ʼ": " ", "'": " ", "’": " "})


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().translate(_EXTRA))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _entries() -> List[Tuple[str, str, str, str]]:
    out = []
    for kind, table in (("intent", INTENTS), ("device", DEVICES), ("location", LOCATIONS)):
        for canon, langs in table.items():
            for lang, phrases in langs.items():
                out += [(p, kind, canon, lang) for p in phrases]
    out += [(w, "number", str(v), l) for w, (v, l) in NUMBERS.items()]
    out += [(w, "marker", "", l) for l, ws in MARKERS.items() for w in ws]
    return sorted(out, key=lambda e: -len(e[0]))  # longest phrase wins


_ENTRIES = _entries()
_LANGS = ("yo", "ha", "ig", "en")


def _for_language(language):
    """When the speaker has chosen a language, use only its words plus English
    (people mix English device words into Yoruba, Hausa and Igbo)."""
    if language not in _LANGS:
        return _ENTRIES
    return [e for e in _ENTRIES if e[3] in (language, "en")]


def _has(phrase: str, s: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", s) is not None


def _edit1(a: str, b: str) -> bool:
    """True if a and b differ by exactly one insertion, deletion, substitution or swap."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        d = [k for k in range(len(a)) if a[k] != b[k]]
        return len(d) == 1 or (len(d) == 2 and d[1] == d[0] + 1
                               and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]])
    long_, short = (a, b) if len(a) > len(b) else (b, a)
    return any(long_[:k] + long_[k + 1:] == short for k in range(len(long_)))


def _correct(norm: str, entries) -> str:
    """Repair one-letter ASR slips ("fitali" for "fitila") by snapping words of 5+ letters
    to the single known word they are one edit away from. Exact words are never changed,
    and a word that is one edit from two different known words is left alone."""
    vocab = {e[0] for e in entries if " " not in e[0] and len(e[0]) >= 5}
    out = []
    for tok in norm.split():
        if len(tok) >= 5 and tok not in vocab and not tok.isdigit():
            close = [w for w in vocab if _edit1(tok, w)]
            tok = close[0] if len(close) == 1 else tok
        out.append(tok)
    return " ".join(out)


def parse(text: str, language=None) -> Command:
    """parse(text, language=None) -> Command. `language` is the speaker's choice."""
    norm = _correct(normalise(text), _for_language(language))
    s = f" {norm} "
    found: Dict[str, str] = {}
    locations_found: List[str] = []
    votes: Dict[str, int] = {}
    for phrase, kind, canon, lang in _for_language(language):
        if _has(phrase, s):
            # consume the match so shorter phrases cannot re-match inside it
            s = re.sub(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", " # ", s)
            if kind == "location":
                if canon not in locations_found:
                    locations_found.append(canon)
            elif kind in ("device", "number"):
                found.setdefault(kind, canon)
            votes[lang] = votes.get(lang, 0) + 1
    digits = re.search(r"(?<![a-z0-9])\d+(?![a-z0-9])", s)
    value = int(digits.group()) if digits else (int(found["number"]) if "number" in found else None)

    if "all" in locations_found:
        location = "all"
    elif len(locations_found) > 1:
        location = locations_found
    elif len(locations_found) == 1:
        location = locations_found[0]
    else:
        location = None

    if language in _LANGS:
        detected = language
    else:
        non_en = {l: n for l, n in votes.items() if l != "en"}
        detected = max(non_en, key=non_en.get) if non_en else ("en" if votes else None)
    langs = (language, "en") if language in _LANGS else _LANGS
    intent = _pick_intent(f" {norm} ", value, found.get("device"), langs)
    return Command(intent, found.get("device"), location, value, detected)


def _pick_intent(s: str, value, device, langs=_LANGS) -> str:
    """Choose one intent from every intent word present, by priority:
    query > set_level > turn_off > turn_on."""
    hits = {canon for canon, table in INTENTS.items()
            if any(_has(p, s) for l, phrases in table.items() if l in langs for p in phrases)}
    if _has("is", s) and device and "en" in langs:  # "is the light on in the kitchen"
        hits.add("query_status")
    for canon in ("query_status", "set_level", "turn_off", "turn_on"):
        if canon in hits and (canon != "set_level" or value is not None):
            return canon
    if value is not None and device:
        return "set_level"
    return "unknown"