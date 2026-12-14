"""Timestamped action log in SQLite. Records every command, executed or not."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone

_COLS = ("ts", "raw_text", "intent", "device", "location", "value", "language", "status", "message")


def _serialize_location(loc) -> str | None:
    if loc is None:
        return None
    if isinstance(loc, list):
        return json.dumps(loc)
    return str(loc)


def _deserialize_location(val):
    if isinstance(val, str) and val.startswith("["):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass
    return val


class ActionLog:
    def __init__(self, path: str = ":memory:"):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "ts TEXT, raw_text TEXT, intent TEXT, device TEXT, location TEXT, "
            "value INTEGER, language TEXT, status TEXT, message TEXT)"
        )

    def add(self, *, raw_text="", command=None, status: str, message: str) -> None:
        c = command.to_dict() if command else {}
        row = (
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            raw_text,
            c.get("intent"),
            c.get("device"),
            _serialize_location(c.get("location")),
            c.get("value"),
            c.get("language"),
            status,
            message,
        )
        with self._lock:
            self._db.execute(f"INSERT INTO actions ({','.join(_COLS)}) VALUES ({','.join('?' * 9)})", row)
            self._db.commit()

    def recent(self, limit: int = 50) -> list:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, " + ",".join(_COLS) + " FROM actions ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["location"] = _deserialize_location(item.get("location"))
            out.append(item)
        return out

    def clear(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM actions")
            self._db.commit()