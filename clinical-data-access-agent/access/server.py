"""MCP server that gives an AI assistant safe, policy-checked access to the clinical test database.

Every tool call is evaluated by the policy engine first and written to the audit log.
The assistant can only see the columns the policy allows, results are capped, and
external users only get aggregated counts with small cells suppressed.

Run:  python -m access.server          (stdio transport, for MCP clients such as Claude Desktop)

Note: in this demo the caller states its role. In production the role must come from
an authenticated identity (for example an OAuth token), never from the request itself.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import audit, db
from .policy import AccessRequest, PolicyEngine

engine = PolicyEngine()
server = MCPServer(
    name="clinical-data-access",
    instructions=("Read-only access to a synthetic clinical trial test database. Always call check_access "
                  "before querying. Respect the obligations returned with each decision."),
)


@server.tool()
def list_datasets() -> list[dict]:
    """List the datasets in the test database with their protection level."""
    return [{"dataset": k, **v} for k, v in engine.policy["datasets"].items()]


@server.tool()
def describe_dataset(dataset: str) -> dict:
    """Show a dataset's columns and the sensitivity class of each one."""
    if dataset not in db.TABLE_COLUMNS:
        return {"error": f"Unknown dataset '{dataset}'"}
    return {"dataset": dataset, "level": engine.dataset_level(dataset),
            "columns": {c: engine.column_class(c) for c in db.TABLE_COLUMNS[dataset]}}


@server.tool()
def check_access(role: str, purpose: str, dataset: str, columns: list[str]) -> dict:
    """Ask the policy engine whether a role may access these columns for this purpose."""
    req = AccessRequest(role, purpose, dataset, columns)
    decision = engine.evaluate(req).to_dict()
    audit.record("check_access", req.__dict__, decision)
    return decision


@server.tool()
def query_dataset(role: str, purpose: str, dataset: str, columns: list[str], limit: int = 50) -> dict:
    """Return rows, but only if the policy permits every requested column."""
    req = AccessRequest(role, purpose, dataset, columns)
    decision = engine.evaluate(req)
    if decision.effect != "permit":
        audit.record("query_refused", req.__dict__, decision.to_dict())
        return {"status": decision.effect, "reasons": decision.reasons,
                "next_step": "Submit the request for human review." if decision.effect == "needs_review" else None}
    if "aggregate_results_only" in decision.obligations:
        audit.record("query_refused", req.__dict__, decision.to_dict(), {"why": "aggregate only"})
        return {"status": "deny", "reasons": ["This role may only receive aggregated results. Use aggregate_counts."]}
    rows = db.query(dataset, decision.allowed_columns, limit)
    audit.record("query", req.__dict__, decision.to_dict(), {"rows_returned": len(rows)})
    return {"status": "permit", "obligations": decision.obligations, "rows": rows}


@server.tool()
def aggregate_counts(role: str, purpose: str, dataset: str, group_by: list[str]) -> dict:
    """Return subject counts by group. Cells with fewer than 5 subjects are suppressed."""
    req = AccessRequest(role, purpose, dataset, group_by)
    decision = engine.evaluate(req)
    if decision.effect != "permit":
        audit.record("aggregate_refused", req.__dict__, decision.to_dict())
        return {"status": decision.effect, "reasons": decision.reasons}
    rows = db.aggregate(dataset, group_by)
    audit.record("aggregate", req.__dict__, decision.to_dict(), {"groups_returned": len(rows)})
    return {"status": "permit", "obligations": decision.obligations, "rows": rows}


def main() -> None:
    if not db.DB_PATH.exists():
        db.build()
    server.run("stdio")


if __name__ == "__main__":
    main()
