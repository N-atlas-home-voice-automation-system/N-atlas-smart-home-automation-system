"""Glue: text/command -> validate -> actuator -> log -> feedback."""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, List, Optional

from .actionlog import ActionLog
from .actuator import Actuator, ActuatorError, SimulatedActuator
from .schemas import LANGUAGES, ROOM_DEVICES, Command, CommandError, Device, Intent, Location, LocationType
from .validator import OK, REJECTED, Validator

EXECUTED, FAILED = "executed", "failed"
Parser = Callable[..., Command]  # parse(text, language=None); may return a Command or a dict

_ALL_ROOMS: List[Location] = [
    Location.BEDROOM,
    Location.LIVING_ROOM,
    Location.KITCHEN,
]


def _resolve_rooms(loc: LocationType, dev: Device) -> List[Location]:
    if loc == Location.ALL.value:
        return [r for r in _ALL_ROOMS if dev in ROOM_DEVICES.get(r, ())]
    if isinstance(loc, list):
        return [Location(r) for r in loc]
    return [Location(loc)]  # type: ignore[arg-type]


def _matches_location(state_loc: str, cmd_loc: LocationType) -> bool:
    if not cmd_loc or cmd_loc == Location.ALL.value:
        return True
    if isinstance(cmd_loc, list):
        return state_loc in cmd_loc
    return state_loc == cmd_loc


class Dispatcher:
    def __init__(self, actuator: Actuator, log: ActionLog, validator: Validator,
                 parser: Optional[Parser] = None):
        self.actuator, self.log, self.validator, self.parser = actuator, log, validator, parser
        self.last_location: Optional[str] = None

    def handle_text(self, text: str, language: Optional[str] = None) -> dict:
        """Transcript (or typed text) + the speaker's chosen language -> parser -> handle_command."""
        if self.parser is None:
            raise RuntimeError("no parser configured")
        lang = language if language in LANGUAGES else None
        try:
            cmd = self.parser(text, lang)
            if not isinstance(cmd, Command):
                cmd = Command.from_dict(cmd)  # raises CommandError on bad shape
            if lang:
                cmd = replace(cmd, language=lang)  # the speaker's choice wins
        except CommandError as e:
            result = self._finish(REJECTED, f"Could not read the parsed command: {e}", None, text)
        else:
            result = self.handle_command(cmd, text)
        result["parser"] = getattr(self.parser, "last_source", "keyword")
        return result

    def handle_command(self, cmd: Command, raw_text: str = "") -> dict:
        v = self.validator.validate(cmd, self.last_location)
        if v.status != OK:
            return self._finish(v.status, v.message, v.command, raw_text)
        c = v.command
        try:
            if c.intent == Intent.QUERY_STATUS.value:
                states = [
                    s for s in self.actuator.get_all_states()
                    if (not c.device or s.device == c.device)
                    and _matches_location(s.location, c.location)
                ]
                return self._finish(EXECUTED, self._describe(states), c, raw_text, states)

            dev = Device(c.device)
            rooms = _resolve_rooms(c.location, dev)
            if not rooms:
                dev_label = dev.value.replace("_", " ")
                return self._finish(FAILED, f"No {dev_label} found in those rooms.", c, raw_text)

            updated_states = []
            for loc in rooms:
                if c.intent == Intent.TURN_ON.value:
                    s = self.actuator.turn_on(dev, loc)
                elif c.intent == Intent.TURN_OFF.value:
                    s = self.actuator.turn_off(dev, loc)
                else:
                    s = self.actuator.set_level(dev, loc, c.value)
                updated_states.append(s)
        except ActuatorError as e:
            return self._finish(FAILED, str(e), c, raw_text)

        if isinstance(c.location, str) and c.location != Location.ALL.value:
            self.last_location = c.location
        elif isinstance(c.location, list) and c.location:
            self.last_location = c.location[0]

        return self._finish(EXECUTED, self._describe(updated_states), c, raw_text, updated_states)

    @staticmethod
    def _describe(states) -> str:
        if not states:
            return "Nothing matched."
        parts = [
            f"{s.device.replace('_', ' ')} in {s.location.replace('_', ' ')} is "
            + (f"on (level {s.level})" if s.on else "off")
            for s in states[:9]
        ]
        return "; ".join(parts).capitalize() + "."

    def _finish(self, status, message, cmd, raw_text, states=None) -> dict:
        self.log.add(raw_text=raw_text, command=cmd, status=status, message=message)
        return {"status": status, "message": message,
                "command": cmd.to_dict() if cmd else None,
                "states": [s.to_dict() for s in (states or [])]}


def build_dispatcher(parser: Optional[Parser] = None, log_path: str = ":memory:",
                     default_location: Optional[str] = None) -> Dispatcher:
    """Default wiring. Swap SimulatedActuator for GPIOActuator here later."""
    if parser is None:
        from .mock_parser import parse as parser
    return Dispatcher(SimulatedActuator(), ActionLog(log_path), Validator(default_location), parser)