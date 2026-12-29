"""Triage agent for clinical data access requests (human in the loop).

The agent reads a request, uses the MCP server's tools to describe the dataset and check
the policy, then sorts the request:

  * standard     -> the policy permits it; the agent fetches the data through the MCP tools.
  * non-standard -> the policy says needs_review; the agent drafts an anonymization plan
                    and files it as PENDING. Nothing is released until a person approves it
                    with agent/review.py.
  * refused      -> the policy denies it; the agent explains why and suggests a safer
                    alternative where one exists.

The plan is built by deterministic rules so it is predictable and auditable. If
ANTHROPIC_API_KEY and CLAUDE_MODEL are set, the agent also asks Claude for a short
plain-language summary for the reviewer; the decision itself never depends on the LLM.

Usage:
    python -m agent.triage examples/request_external_race.json
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from mcp import Client

from access import audit, db
from access.server import server

ROOT = Path(__file__).resolve().parents[1]
PENDING = ROOT / "requests" / "pending"

# What the agent proposes for each column class it is not allowed to release as-is.
PLAN_BY_CLASS = {
    "direct_identifier": "Remove. Direct identifiers are never released.",
    "pseudonymous_id": "Re-pseudonymize with a key unique to this recipient, so IDs cannot be linked to other releases.",
    "sensitive": "Release only as aggregated counts with cells under 5 suppressed, or generalize categories.",
    "quasi_identifier": "Generalize further (wider bands) and re-check k-anonymity before release.",
}


async def _call(client: Client, tool: str, args: dict) -> dict | list:
    result = await client.call_tool(tool, args)
    return json.loads(result.content[0].text)


def draft_plan(request: dict, description: dict, decision: dict) -> dict:
    classes = description["columns"]
    steps = []
    for col in decision["review_columns"] + decision["denied_columns"]:
        cls = classes.get(col, "direct_identifier")
        steps.append({"column": col, "class": cls, "proposed_action": PLAN_BY_CLASS[cls]})
    if "aggregate_results_only" in decision["obligations"]:
        steps.append({"column": "*", "class": "release_format",
                      "proposed_action": "Deliver aggregated tables only, with a signed data use agreement."})
    return {
        "request": request,
        "policy_decision": decision,
        "proposed_plan": steps,
        "risk_checks_required": ["k-anonymity >= 5 on AGEGR, SEX, RACE, REGION", "no free text", "no exact dates"],
        "status": "PENDING_HUMAN_REVIEW",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def llm_summary(plan: dict) -> str | None:
    """Optional: a short summary for the reviewer, written by Claude. Skipped without a key."""
    if not (os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("CLAUDE_MODEL")):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=os.environ["CLAUDE_MODEL"], max_tokens=300,
        messages=[{"role": "user", "content": "Summarize this clinical data access request and the proposed "
                   "anonymization plan in 3 plain sentences for a human reviewer. Do not add new steps.\n\n"
                   + json.dumps(plan, indent=2)}])
    return msg.content[0].text


async def triage(request: dict) -> dict:
    async with Client(server) as client:
        description = await _call(client, "describe_dataset", {"dataset": request["dataset"]})
        decision = await _call(client, "check_access", {k: request[k] for k in ("role", "purpose", "dataset", "columns")})

        if decision["effect"] == "permit":
            tool = "aggregate_counts" if "aggregate_results_only" in decision["obligations"] else "query_dataset"
            args = {k: request[k] for k in ("role", "purpose", "dataset")}
            args.update({"group_by": request["columns"]} if tool == "aggregate_counts" else {"columns": request["columns"], "limit": 5})
            data = await _call(client, tool, args)
            return {"classification": "standard", "decision": decision, "preview": data}

        if decision["effect"] == "deny":
            audit.record("request_refused", request, decision)
            suggestion = None
            if description.get("level") == "identifiable":
                suggestion = f"Request the anonymized dataset ({request['dataset'].replace('_raw', '_anon')}) instead."
            return {"classification": "refused", "decision": decision, "suggestion": suggestion}

        plan = draft_plan(request, description, decision)
        summary = llm_summary(plan)
        if summary:
            plan["reviewer_summary"] = summary
        PENDING.mkdir(parents=True, exist_ok=True)
        req_id = f"REQ-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        plan["request_id"] = req_id
        (PENDING / f"{req_id}.json").write_text(json.dumps(plan, indent=2))
        audit.record("plan_drafted", request, decision, {"request_id": req_id})
        return {"classification": "non-standard", "request_id": req_id, "plan": plan}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m agent.triage <request.json>")
    if not db.DB_PATH.exists():
        db.build()
    request = json.loads(Path(sys.argv[1]).read_text())
    result = asyncio.run(triage(request))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
