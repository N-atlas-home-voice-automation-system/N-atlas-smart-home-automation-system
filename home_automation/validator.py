"""Decides whether a parsed command can run, needs a question, or is rejected."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from .schemas import LEVEL_RANGES, ROOM_DEVICES, Command, Device, Intent, Location, LocationType

OK, CLARIFY, REJECTED = "ok", "clarify", "rejected"
_DEVICES = {d.value for d in Device}
_LOCATIONS = {l.value for l in Location}
_INTENTS = {i.value for i in Intent}


@dataclass
class Validation:
    status: str
    message: str
    command: Command


def _validate_location_value(loc: LocationType) -> tuple[bool, Optional[str]]:
    if loc is None:
        return True, None
    if isinstance(loc, str):
        if loc not in _LOCATIONS:
            return False, f"I do not know a room called '{loc}'."
        return True, None
    if isinstance(loc, list):
        if not loc:
            return True, None
        for item in loc:
            if not isinstance(item, str) or item not in _LOCATIONS or item == Location.ALL.value:
                return False, f"I do not know a room called '{item}'."
        return True, None
    return False, "Invalid room specification."


class Validator:
    def __init__(self, default_location: Optional[str] = None):
        self.default_location = default_location

    def validate(self, cmd: Command, last_location: Optional[str] = None) -> Validation:
        if cmd.intent not in _INTENTS or cmd.intent == Intent.UNKNOWN.value:
            return Validation(REJECTED, "Sorry, I did not understand that command.", cmd)

        if cmd.device is not None and cmd.device not in _DEVICES:
            return Validation(REJECTED, f"I do not control a '{cmd.device.replace('_', ' ')}'.", cmd)

        loc_ok, loc_err = _validate_location_value(cmd.location)
        if not loc_ok:
            return Validation(REJECTED, loc_err or "Unknown room.", cmd)

        # Status queries may omit device and location: they report whatever matches.
        if cmd.intent == Intent.QUERY_STATUS.value:
            return Validation(OK, "ok", cmd)

        if cmd.device is None:
            return Validation(
                CLARIFY,
                "You did not specify the device. Please repeat the command.",
                cmd,
            )
        if cmd.location is None:
            return Validation(
                CLARIFY,
                "You did not specify the room. Please repeat the command.",
                cmd,
            )

        dev_enum = Device(cmd.device)
        dev_label = cmd.device.replace("_", " ")
        if isinstance(cmd.location, str) and cmd.location != Location.ALL.value:
            loc_enum = Location(cmd.location)
            if dev_enum not in ROOM_DEVICES.get(loc_enum, ()):
                room_label = cmd.location.replace("_", " ")
                return Validation(
                    REJECTED,
                    f"There is no {dev_label} in the {room_label}. Please repeat the command.",
                    cmd,
                )
        elif isinstance(cmd.location, list):
            valid_rooms = [r for r in cmd.location if dev_enum in ROOM_DEVICES.get(Location(r), ())]
            if not valid_rooms:
                return Validation(
                    REJECTED,
                    f"There is no {dev_label} in those rooms. Please repeat the command.",
                    cmd,
                )
            cmd = replace(cmd, location=valid_rooms[0] if len(valid_rooms) == 1 else valid_rooms)

        if cmd.intent == Intent.SET_LEVEL.value:
            if cmd.value is None:
                return Validation(CLARIFY, f"What level should the {dev_label} be set to?", cmd)
            lo, hi = LEVEL_RANGES[dev_enum]
            if not lo <= cmd.value <= hi:
                return Validation(REJECTED, f"The {dev_label} level must be between {lo} and {hi}.", cmd)

        return Validation(OK, "ok", cmd)