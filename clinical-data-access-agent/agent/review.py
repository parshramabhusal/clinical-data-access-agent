"""Human review step: approve or reject a pending anonymization plan.

Usage:
    python -m agent.review list
    python -m agent.review approve REQ-20261229190000 --reviewer "P. Bhusal" --note "Aggregates only"
    python -m agent.review reject  REQ-20261229190000 --reviewer "P. Bhusal" --note "Purpose not covered by consent"
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from access import audit

ROOT = Path(__file__).resolve().parents[1]
PENDING, DONE = ROOT / "requests" / "pending", ROOT / "requests" / "decided"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["list", "approve", "reject"])
    p.add_argument("request_id", nargs="?")
    p.add_argument("--reviewer")
    p.add_argument("--note", default="")
    a = p.parse_args()

    if a.action == "list":
        for f in sorted(PENDING.glob("*.json")):
            plan = json.loads(f.read_text())
            print(f"{plan['request_id']}: {plan['request']['role']} wants {plan['request']['dataset']} for {plan['request']['purpose']}")
        return
    if not a.request_id or not a.reviewer:
        raise SystemExit("approve/reject need a request_id and --reviewer")
    src = PENDING / f"{a.request_id}.json"
    plan = json.loads(src.read_text())
    plan["status"] = "APPROVED" if a.action == "approve" else "REJECTED"
    plan["review"] = {"reviewer": a.reviewer, "note": a.note, "decided_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    DONE.mkdir(parents=True, exist_ok=True)
    (DONE / src.name).write_text(json.dumps(plan, indent=2))
    src.unlink()
    audit.record(f"plan_{plan['status'].lower()}", plan["request"], plan["policy_decision"], {"request_id": a.request_id, **plan["review"]})
    print(f"{a.request_id}: {plan['status']} by {a.reviewer}")


if __name__ == "__main__":
    main()
