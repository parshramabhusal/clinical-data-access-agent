"""Append-only audit log of every access decision (JSON Lines)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

AUDIT_PATH = Path(__file__).resolve().parents[1] / "audit" / "access_log.jsonl"


def record(event: str, request: dict, decision: dict, extra: dict | None = None, path: Path = AUDIT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event,
             "request": request, "decision": decision}
    if extra:
        entry.update(extra)
    with path.open("a") as f:
        f.write(json.dumps(entry) + "\n")
