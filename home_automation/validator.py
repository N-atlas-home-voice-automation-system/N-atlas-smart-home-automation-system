"""Decides whether a parsed command can run, needs a question, or is rejected."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Optional

from .schemas import LEVEL_RANGES, ROOM_DEVICES, Command, Device, Intent, Location, LocationType

OK, CLARIFY, REJECTED = "ok", "clarify", "rejected"
_DEVICES = {d.value for d in Device}
_LOCATIONS = {l.value for l in Location}
_INTENTS = {i.value for i in Intent}

# Devices that default to the whole house ("all") when no room is specified
WHOLE_HOUSE_WHEN_OMITTED: set[str] = {Device.LIGHT.value}

NatlasResolver = Callable[[Command, Optional[str]], Optional[Command]]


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


def _infer_missing_room(dev_enum: Device) -> Optional[str]:
    """Infer a single room for unique-room devices, or 'all' for configured whole-house devices."""
    matching_rooms = [
        loc.value
        for loc, devices in ROOM_DEVICES.items()
        if loc != Location.ALL and dev_enum in devices
    ]
    if len(matching_rooms) == 1:
        return matching_rooms[0]
    if dev_enum.value in WHOLE_HOUSE_WHEN_OMITTED and Location.ALL.value in _LOCATIONS:
        return Location.ALL.value
    return None


class Validator:
    def __init__(
        self,
        default_location: Optional[str] = None,
        natlas_resolver: Optional[NatlasResolver] = None,
    ):
        self.default_location = default_location
        self.natlas_resolver = natlas_resolver

    def validate(self, cmd: Command, last_location: Optional[str] = None) -> Validation:
        # 1. Check intent first
        if cmd.intent not in _INTENTS or cmd.intent == Intent.UNKNOWN.value:
            return Validation(REJECTED, "Sorry, I did not understand that command.", cmd)

        # 2. If device/room is unknown or missing, let N-ATLaS resolver try if configured
        has_unknown_device = cmd.device is not None and cmd.device not in _DEVICES
        loc_ok, loc_err = _validate_location_value(cmd.location)
        missing_slot = cmd.intent != Intent.QUERY_STATUS.value and (
            cmd.device is None or cmd.location is None
        )

        if (has_unknown_device or not loc_ok or missing_slot) and self.natlas_resolver is not None:
            resolved = self.natlas_resolver(cmd, last_location)
            if resolved is not None:
                cmd = resolved
                loc_ok, loc_err = _validate_location_value(cmd.location)

        # 3. Validate device and room names
        if cmd.device is not None and cmd.device not in _DEVICES:
            return Validation(
                REJECTED,
                f"I do not control a '{cmd.device.replace('_', ' ')}'.",
                cmd,
            )

        if not loc_ok:
            return Validation(REJECTED, loc_err or "Unknown room.", cmd)

        if cmd.intent == Intent.QUERY_STATUS.value:
            return Validation(OK, "ok", cmd)

        if cmd.device is None:
            return Validation(
                CLARIFY,
                "You did not specify the device. Please repeat the command.",
                cmd,
            )

        dev_enum = Device(cmd.device)

        # 4. Infer room when omitted for single-room devices or WHOLE_HOUSE_WHEN_OMITTED devices
        if cmd.location is None:
            inferred_room = _infer_missing_room(dev_enum)
            if inferred_room is not None:
                cmd = replace(cmd, location=inferred_room)
            else:
                return Validation(
                    CLARIFY,
                    "You did not specify the room. Please repeat the command.",
                    cmd,
                )

        # 5. Enforce room-device compatibility and allowed level ranges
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
                return Validation(
                    REJECTED,
                    f"The {dev_label} level must be between {lo} and {hi}.",
                    cmd,
                )

        return Validation(OK, "ok", cmd)