"""N-ATLaS parser: asks the model for strict JSON, validates it, retries, falls back.

N-ATLaS (NCAIR1/N-ATLaS, Llama-3 8B) is gated and large. Serve it behind any
OpenAI-compatible endpoint (vLLM, Ollama, llama.cpp server, a hosted GPU) and set:
  NATLAS_BASE_URL      e.g. http://localhost:8000/v1
  NATLAS_MODEL         model name the server uses (default NCAIR1/N-ATLaS)
  NATLAS_API_KEY       optional
  NATLAS_TIMEOUT       seconds (default 60)
  NATLAS_MAX_RETRIES   retries on malformed JSON (default 2)
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from typing import Optional

from . import mock_parser
from .schemas import Command, CommandError

log = logging.getLogger(__name__)
NAMES = {"yo": "Yoruba", "ha": "Hausa", "ig": "Igbo", "en": "English"}

# Common code-switched / phonetic loanword variants seen in Nigerian speech
CODESWITCH_MAP = {
    r"\blaiti?\b": "light",
    r"\bfani?\b": "fan",
    r"\btifi?\b": "tv",
    r"\bbedrum\b": "bedroom",
    r"\b(parlour|palo)\b": "parlor",
    r"\b(kichin|kicin)\b": "kitchen",
}

GLOSSARY = """Domain Glossary:
- Devices (canonical -> examples/terms):
  - light -> light, ina (yo), fitila (ha), oku / ọkụ (ig), lamp, bulb
  - fan -> fan, afẹfẹ (yo), fanka (ha), ifufe (ig)
  - tv -> tv, television, telifisan (yo), talabijin (ha), telivishon (ig)
  - gas_cooker -> gas cooker, gas, stove, cooker, adogun gaasi (yo), risho (ha), ekwu gas (ig)
  - microwave -> microwave, oven, kitchen appliance, appliance, maikiroweefu (yo)
- Rooms (canonical -> examples/terms):
  - bedroom -> bedroom, yara (yo), dakin kwana (ha), ime ụlọ / bedroom (ig)
  - living_room -> living room, parlor, sitting room, yara ibugbe / palọ (yo), falo / parlour (ha), ime ụlọ nnabata / parlor (ig)
  - kitchen -> kitchen, idana (yo), kicin (ha), kichin / ụlọ nri (ig)
  - all -> whole house, every room, all rooms, in the house, gbogbo ile (yo), gaba daya gida (ha), ulo niile (ig)
- Intents: turn_on, turn_off, set_level, query_status, unknown."""

SYSTEM = f"""You turn one smart-home voice command into JSON. The command may be Yoruba, Hausa, Igbo or English, and frequently code-switches or mixes English words (such as light, fan, TV, gas cooker, microwave, bedroom, parlor, kitchen, on, off) inside Yoruba, Hausa, or Igbo sentences.
Reply with ONLY one JSON object, no explanation, no code fences, with exactly these keys:
  "intent": "turn_on" | "turn_off" | "set_level" | "query_status" | "unknown"
  "device": "light" | "fan" | "tv" | "gas_cooker" | "microwave" | null
  "location": "bedroom" | "living_room" | "kitchen" | "all" | ["bedroom", "living_room"] | null
  "value": integer or null (a level such as fan speed 2 or gas cooker level 2; spoken numbers become digits)
  "language": "yo" | "ha" | "ig" | "en"
Rules: use null for anything the command does not say; never guess a room; use "all" for the whole house or every room; use a list of room names when multiple specific rooms are named; use "unknown" if the command is not about an allowed home device.

{GLOSSARY}"""

SHOTS = [
    ("Yoruba", "Pa ina ninu yara mi", '{"intent":"turn_off","device":"light","location":"bedroom","value":null,"language":"yo"}'),
    ("Yoruba", "Tan light ni bedroom", '{"intent":"turn_on","device":"light","location":"bedroom","value":null,"language":"yo"}'),
    ("Yoruba", "Sanya fan naa si 2", '{"intent":"set_level","device":"fan","location":null,"value":2,"language":"yo"}'),
    ("Hausa", "Kashe fitila a dakin kwana", '{"intent":"turn_off","device":"light","location":"bedroom","value":null,"language":"ha"}'),
    ("Hausa", "Please kashe fan din a parlor", '{"intent":"turn_off","device":"fan","location":"living_room","value":null,"language":"ha"}'),
    ("Hausa", "Kunna talabijin a falo", '{"intent":"turn_on","device":"tv","location":"living_room","value":null,"language":"ha"}'),
    ("Igbo", "Gbanye oku n'ulo nri", '{"intent":"turn_on","device":"light","location":"kitchen","value":null,"language":"ig"}'),
    ("Igbo", "Biko gbanyuo TV na kitchen", '{"intent":"turn_off","device":"tv","location":"kitchen","value":null,"language":"ig"}'),
    ("English", "set the fan to 3 in the kitchen", '{"intent":"set_level","device":"fan","location":"kitchen","value":3,"language":"en"}'),
    ("English", "turn on the light in the house", '{"intent":"turn_on","device":"light","location":"all","value":null,"language":"en"}'),
    ("English", "turn on the fan in the living room and bedroom", '{"intent":"turn_on","device":"fan","location":["living_room","bedroom"],"value":null,"language":"en"}'),
    ("English", "turn on the gas cooker in the kitchen", '{"intent":"turn_on","device":"gas_cooker","location":"kitchen","value":null,"language":"en"}'),
    ("English", "what is the weather", '{"intent":"unknown","device":null,"location":null,"value":null,"language":"en"}'),
]


def _normalize_codeswitch(text: str) -> str:
    """Normalize common code-switched loanwords/phonetic slips while keeping original phrasing."""
    cleaned = text.strip()
    for pattern, replacement in CODESWITCH_MAP.items():
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    return cleaned


class ParserUnavailable(RuntimeError):
    """The model endpoint could not be reached or answered nonsense at the HTTP level."""


class NatlasParser:
    def __init__(self, base_url=None, model=None, api_key=None, timeout=None, retries=None, fallback=True):
        self.base = (base_url or os.getenv("NATLAS_BASE_URL", "http://localhost:8000/v1")).rstrip("/")
        self.model = model or os.getenv("NATLAS_MODEL", "NCAIR1/N-ATLaS")
        self.key = api_key or os.getenv("NATLAS_API_KEY", "")
        self.timeout = float(timeout or os.getenv("NATLAS_TIMEOUT", 60))
        self.retries = int(retries if retries is not None else os.getenv("NATLAS_MAX_RETRIES", 2))
        self.fallback = fallback
        self.last_source = "n-atlas"
        self.last_model = self.model
        self.last_latency_ms: Optional[float] = None

    def __call__(self, text: str, language: Optional[str] = None) -> Command:
        started = time.perf_counter()
        prepared_text = _normalize_codeswitch(text)
        messages = self._messages(prepared_text, language)
        try:
            for _ in range(self.retries + 1):
                try:
                    reply = self._chat(messages)
                except ParserUnavailable as e:
                    if not self.fallback:
                        raise
                    log.warning("N-ATLaS unreachable (%s); using keyword parser", e)
                    self.last_source = "keyword (model unreachable)"
                    return mock_parser.parse(prepared_text, language)
                try:
                    cmd = self._to_command(reply)
                    self.last_source = "n-atlas"
                    self.last_model = self.model
                    return cmd
                except CommandError as e:
                    log.warning("bad model output %r: %s", reply[:120], e)
                    messages = messages + [
                        {"role": "assistant", "content": reply},
                        {"role": "user", "content": "That was not valid. Reply with ONLY the JSON object."},
                    ]
            if not self.fallback:
                raise CommandError("model did not return valid JSON")
            self.last_source = "keyword (bad model output)"
            return mock_parser.parse(prepared_text, language)
        finally:
            self.last_latency_ms = round((time.perf_counter() - started) * 1000, 2)

    def _messages(self, text, language):
        msgs = [{"role": "system", "content": SYSTEM}]
        for lang, said, answer in SHOTS:
            msgs += [
                {"role": "user", "content": f"Language: {lang}\nCommand: {said}"},
                {"role": "assistant", "content": answer},
            ]
        hint = NAMES.get(language, "unknown")
        msgs.append({"role": "user", "content": f"Language: {hint}\nCommand: {text}"})
        return msgs

    def _chat(self, messages) -> str:
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 120,
        }).encode()
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(self.base + "/chat/completions", data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.load(r)["choices"][0]["message"]["content"]
        except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError) as e:
            raise ParserUnavailable(str(e))

    @staticmethod
    def _to_command(reply: str) -> Command:
        m = re.search(r"\{.*?\}", reply, re.DOTALL)
        if not m:
            raise CommandError("no JSON object in reply")
        try:
            cmd = Command.from_dict(json.loads(m.group()))
        except json.JSONDecodeError as e:
            raise CommandError(f"invalid JSON: {e}")

        if cmd.device and cmd.device not in mock_parser.DEVICES:
            cmd.device = getattr(mock_parser.parse(cmd.device.replace("_", " ")), "device") or cmd.device

        def _norm_loc_item(loc_val: str) -> str:
            if loc_val in ("all", "bedroom", "living_room", "kitchen"):
                return loc_val
            parsed_loc = mock_parser.parse(loc_val.replace("_", " ")).location
            if isinstance(parsed_loc, str):
                return parsed_loc
            return loc_val

        if isinstance(cmd.location, str):
            cmd.location = _norm_loc_item(cmd.location)
        elif isinstance(cmd.location, list):
            normalized_list = []
            for item in cmd.location:
                if isinstance(item, str):
                    mapped = _norm_loc_item(item)
                    if mapped == "all":
                        cmd.location = "all"
                        break
                    if mapped not in normalized_list:
                        normalized_list.append(mapped)
            else:
                cmd.location = normalized_list[0] if len(normalized_list) == 1 else (normalized_list or None)

        return cmd