"""Actuator interface (the hardware boundary) and the simulator that implements it.

A future GPIOActuator subclasses Actuator and nothing upstream changes.
See docs/ACTUATOR_SPEC.md.
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import List

from .schemas import DEFAULT_LEVELS, LEVEL_RANGES, ROOM_DEVICES, Device, Location


class ActuatorError(RuntimeError):
    """The device could not be driven (hardware fault, unknown pin, ...)."""


@dataclass
class DeviceState:
    device: str
    location: str
    on: bool
    level: int  # fan speed / brightness % / volume / heat / power; 0 when fully off

    def to_dict(self) -> dict:
        return asdict(self)


class Actuator(ABC):
    """Hardware-agnostic device control. Inputs are already validated by the
    Validator; implementations only drive the device and report resulting state."""

    @abstractmethod
    def turn_on(self, device: Device, location: Location) -> DeviceState: ...

    @abstractmethod
    def turn_off(self, device: Device, location: Location) -> DeviceState: ...

    @abstractmethod
    def set_level(self, device: Device, location: Location, level: int) -> DeviceState:
        """level 0 means off; level > 0 means on at that level."""

    @abstractmethod
    def get_state(self, device: Device, location: Location) -> DeviceState: ...

    @abstractmethod
    def get_all_states(self) -> List[DeviceState]: ...


class SimulatedActuator(Actuator):
    """In-memory virtual home with room-specific appliances, thread-safe."""

    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._states = {
                (d, l): DeviceState(d.value, l.value, False, 0)
                for l, devs in ROOM_DEVICES.items()
                for d in devs
            }

    def _get(self, device, location) -> DeviceState:
        try:
            return self._states[(Device(device), Location(location))]
        except (KeyError, ValueError):
            raise ActuatorError(f"no such device: {device} in {location}")

    def _copy(self, s: DeviceState) -> DeviceState:
        return DeviceState(**s.to_dict())

    def turn_on(self, device, location):
        with self._lock:
            s = self._get(device, location)
            s.on = True
            if s.level == 0:
                s.level = DEFAULT_LEVELS[Device(device)]
            return self._copy(s)

    def turn_off(self, device, location):
        with self._lock:
            s = self._get(device, location)
            s.on, s.level = False, 0
            return self._copy(s)

    def set_level(self, device, location, level):
        lo, hi = LEVEL_RANGES[Device(device)]
        if not lo <= level <= hi:
            raise ActuatorError(f"level {level} outside {lo}-{hi}")
        with self._lock:
            s = self._get(device, location)
            s.on, s.level = level > 0, level
            return self._copy(s)

    def get_state(self, device, location):
        with self._lock:
            return self._copy(self._get(device, location))

    def get_all_states(self):
        with self._lock:
            return [self._copy(s) for s in self._states.values()]