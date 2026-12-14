import json
import time
from fastapi.testclient import TestClient
from home_automation.api import app

client = TestClient(app)
client.post("/api/reset")

TEST_CASES = [
    # YORUBA
    {"lang": "Yoruba", "text": "Pa ina ninu yara mi", "expected": ("turn_off", "light", "bedroom")},
    {"lang": "Yoruba", "text": "Tan ina palo", "expected": ("turn_on", "light", "living_room")},
    {"lang": "Yoruba", "text": "Sanya fan naa si 2", "expected": ("set_speed", "fan", "living_room")},
    {"lang": "Yoruba", "text": "Pa AC ninu yara", "expected": ("turn_off", "ac", "bedroom")},
    {"lang": "Yoruba", "text": "Ti ilekun iwaju", "expected": ("lock", "door", "front_door")},

    # HAUSA
    {"lang": "Hausa", "text": "Kunna fitilar falo", "expected": ("turn_on", "light", "living_room")},
    {"lang": "Hausa", "text": "Kashe fitilar daki", "expected": ("turn_off", "light", "bedroom")},
    {"lang": "Hausa", "text": "Kunna fanka a falo", "expected": ("turn_on", "fan", "living_room")},
    {"lang": "Hausa", "text": "Kashe AC a daki", "expected": ("turn_off", "ac", "bedroom")},
    {"lang": "Hausa", "text": "Rufe kofar gaba", "expected": ("lock", "door", "front_door")},

    # IGBO
    {"lang": "Igbo", "text": "Gbanye oku ime ulo nnabata", "expected": ("turn_on", "light", "living_room")},
    {"lang": "Igbo", "text": "Gbanyuo oku ime ulo", "expected": ("turn_off", "light", "bedroom")},
    {"lang": "Igbo", "text": "Gbanye fan na ulo nnabata", "expected": ("turn_on", "fan", "living_room")},
    {"lang": "Igbo", "text": "Gbanyuo AC na ime ulo", "expected": ("turn_off", "ac", "bedroom")},
    {"lang": "Igbo", "text": "Kpochie uzo ihu", "expected": ("lock", "door", "front_door")},

    # ENGLISH & CODE-SWITCHED
    {"lang": "English", "text": "Turn on the living room light", "expected": ("turn_on", "light", "living_room")},
    {"lang": "English", "text": "Set the bedroom AC to 22", "expected": ("set_temp", "ac", "bedroom")},
    {"lang": "English", "text": "Turn off the kitchen light", "expected": ("turn_off", "light", "kitchen")},
    {"lang": "Code-Switched", "text": "Tan AC yen in the bedroom", "expected": ("turn_on", "ac", "bedroom")},
    {"lang": "Edge-Case (Invalid)", "text": "Set the front door temperature to 99", "expected": ("REJECT", None, None)},
]

results = []
for case in TEST_CASES:
    t0 = time.perf_counter()
    resp = client.post("/api/command", json={"text": case["text"]})
    latency = round((time.perf_counter() - t0) * 1000, 1)
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"raw": resp.text}

    # Extract parsed action/device/location if present in response
    actions = data.get("actions") or data.get("parsed") or []
    first = actions[0] if isinstance(actions, list) and actions else (actions if isinstance(actions, dict) else {})
    got = (
        first.get("action") if isinstance(first, dict) else None,
        first.get("device") if isinstance(first, dict) else None,
        first.get("location") if isinstance(first, dict) else None,
    )

    if case["expected"][0] == "REJECT":
        passed = resp.status_code >= 400 or data.get("valid") is False or data.get("ok") is False or got == (None, None, None)
    else:
        passed = (resp.status_code == 200 and got == case["expected"])

    results.append({
        **case,
        "status_code": resp.status_code,
        "got": got,
        "passed": passed,
        "ms": latency,
        "detail": data,
    })

print(json.dumps(results, indent=2))