# Actuator interface specification (for the GPIO phase)

The `Actuator` class in `home_automation/actuator.py` is the only boundary between
language understanding and hardware. A `GPIOActuator` for a Raspberry Pi or ESP32 must
subclass it. No change to the parser, validator, dispatcher, API or dashboard is needed.

## Methods

| Method | Meaning | Returns |
| --- | --- | --- |
| `turn_on(device, location)` | Power the device. If it was at level 0, restore the default level. | `DeviceState` |
| `turn_off(device, location)` | Power off; level becomes 0. | `DeviceState` |
| `set_level(device, location, level)` | Level 0 = off; level > 0 = on at that level. | `DeviceState` |
| `get_state(device, location)` | Read the current state. Never changes hardware. | `DeviceState` |
| `get_all_states()` | State of every device in every location. | `list[DeviceState]` |

`device` is a `Device` enum (`light`, `fan`, `tv`); `location` is a `Location` enum
(`bedroom`, `living_room`, `kitchen`). `DeviceState` = `{device, location, on, level}`.

## Level ranges

| Device | Meaning of level | Range | Default when switched on |
| --- | --- | --- | --- |
| fan | speed | 0-5 | 1 |
| light | brightness % | 0-100 | 100 |
| tv | volume | 0-100 | 20 |

Ranges live in `schemas.LEVEL_RANGES`. The Validator rejects out-of-range values before any
actuator is called, but implementations must still raise `ActuatorError` on bad input.

## Contract for implementers

1. **Inputs are pre-validated.** Do not parse text or guess rooms in the actuator.
2. **Return the state read back or confirmed after the action**, not the state that was requested. Real hardware can fail.
3. **Raise `ActuatorError`** for any hardware fault. The dispatcher logs it as `failed` and does not update the last-used room.
4. **Be idempotent.** Turning on a device that is already on is not an error.
5. **Be thread-safe.** FastAPI may call from several threads; guard pin access with a lock as `SimulatedActuator` does.
6. **Keep the pin map in configuration**, a `(device, location) -> pin` table, not in code.
7. **Relays are usually active-low.** Hide that inside the implementation. `on=True` always means the device is powered.

## Sketch

```python
class GPIOActuator(Actuator):
    def __init__(self, pin_map):          # {(Device.LIGHT, Location.BEDROOM): 17, ...}
        self.pin_map = pin_map
        ...                               # set up pins, restore last known state
    def turn_on(self, device, location):
        pin = self.pin_map[(device, location)]   # KeyError -> raise ActuatorError
        ...                               # drive the pin, verify, return DeviceState
```

Fan speed and dimming need PWM or a multi-relay board. Decide this before wiring.

## Risky devices (future)

The proposal calls for a confirmation step before risky devices (for example a heater or
cooker). Add it in the Validator, as a new `needs_confirmation` status, not in the actuator.
Every action, including rejected and failed ones, is already written to the log.

## Swap-in point

`build_dispatcher()` in `dispatcher.py` creates the actuator. Replace `SimulatedActuator()`
with `GPIOActuator(...)` there.
