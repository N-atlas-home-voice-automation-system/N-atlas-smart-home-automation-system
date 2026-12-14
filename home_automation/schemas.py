"""The command contract. The LLM group's parse(text) must produce this shape."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Optional, Union


class Intent(str, Enum):
    TURN_ON = "turn_on"
    TURN_OFF = "turn_off"
    SET_LEVEL = "set_level"
    QUERY_STATUS = "query_status"
    UNKNOWN = "unknown"


class Device(str, Enum):
    LIGHT = "light"
    FAN = "fan"
    TV = "tv"
    GAS_COOKER = "gas_cooker"
    MICROWAVE = "microwave"


class Location(str, Enum):
    BEDROOM = "bedroom"
    LIVING_ROOM = "living_room"
    KITCHEN = "kitchen"
    ALL = "all"


# Which devices exist in each room (realistic home layout).
ROOM_DEVICES = {
    Location.LIVING_ROOM: (Device.LIGHT, Device.FAN, Device.TV),
    Location.BEDROOM: (Device.LIGHT, Device.FAN, Device.TV),
    Location.KITCHEN: (Device.LIGHT, Device.GAS_COOKER, Device.MICROWAVE),
}

LANGUAGES = ("yo", "ha", "ig", "en")  # Yoruba, Hausa, Igbo, English

# Allowed (min, max) level per device.
# Fan = speed (0-5), Light = brightness %, TV = volume %, Gas Cooker = heat level (0-5), Microwave = power %.
LEVEL_RANGES = {
    Device.FAN: (0, 5),
    Device.LIGHT: (0, 100),
    Device.TV: (0, 100),
    Device.GAS_COOKER: (0, 5),
    Device.MICROWAVE: (0, 100),
}

# Level a device takes when switched on from fully off.
DEFAULT_LEVELS = {
    Device.FAN: 1,
    Device.LIGHT: 100,
    Device.TV: 20,
    Device.GAS_COOKER: 2,
    Device.MICROWAVE: 100,
}


class CommandError(ValueError):
    """Raised when parser output is not a well-formed command (bad shape or types)."""


LocationType = Optional[Union[str, list[str]]]


@dataclass
class Command:
    intent: str
    device: Optional[str] = None
    location: LocationType = None
    value: Optional[int] = None
    language: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Any) -> "Command":
        """Build a Command from parser output. Checks shape and types only;
        whether a device/location/value is acceptable is the Validator's job."""
        if not isinstance(data, dict):
            raise CommandError("command must be a JSON object")
        if not isinstance(data.get("intent"), str):
            raise CommandError("'intent' is required and must be a string")

        def clean_str(val: Any, key: str) -> Optional[str]:
            if val is None:
                return None
            if not isinstance(val, str):
                raise CommandError(f"'{key}' must be a string or null")
            cleaned = val.strip().lower().replace(" ", "_")
            return cleaned or None

        def parse_location(raw_loc: Any) -> LocationType:
            if raw_loc is None or raw_loc == "":
                return None
            if isinstance(raw_loc, str):
                return clean_str(raw_loc, "location")
            if isinstance(raw_loc, list):
                rooms: list[str] = []
                for item in raw_loc:
                    cleaned_item = clean_str(item, "location")
                    if cleaned_item and cleaned_item not in rooms:
                        rooms.append(cleaned_item)
                if not rooms:
                    return None
                if "all" in rooms:
                    return "all"
                return rooms[0] if len(rooms) == 1 else rooms
            raise CommandError("'location' must be a string, list of strings, or null")

        value = data.get("value")
        if isinstance(value, bool):
            raise CommandError("'value' must be an integer or null")
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if value is not None and not isinstance(value, int):
            raise CommandError("'value' must be an integer or null")

        return cls(
            intent=clean_str(data.get("intent"), "intent") or "",
            device=clean_str(data.get("device"), "device"),
            location=parse_location(data.get("location")),
            value=value,
            language=clean_str(data.get("language"), "language"),
        )

    def to_dict(self) -> dict:
        return asdict(self)