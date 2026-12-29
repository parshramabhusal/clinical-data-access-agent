import asyncio
import json

import pytest
from mcp import Client

from access import audit, db
from access import server as server_module


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    path = db.build(tmp_path / "test.db", n=200)
    monkeypatch.setattr(db, "DB_PATH", path)
    orig_query, orig_agg = db.query, db.aggregate
    monkeypatch.setattr(db, "query", lambda ds, cols, limit=100, path=path: orig_query(ds, cols, limit, path))
    monkeypatch.setattr(db, "aggregate", lambda ds, gb, path=path, min_cell=5: orig_agg(ds, gb, path, min_cell))
    log = tmp_path / "audit.jsonl"
    orig_record = audit.record
    monkeypatch.setattr(audit, "record", lambda *a, **k: orig_record(*a, **{**k, "path": log}))
    yield log


def call(tool, args):
    async def run():
        async with Client(server_module.server) as c:
            r = await c.call_tool(tool, args)
            return json.loads(r.content[0].text)
    return asyncio.run(run())


def test_tools_are_listed():
    async def run():
        async with Client(server_module.server) as c:
            return {t.name for t in (await c.list_tools()).tools}
    assert {"list_datasets", "describe_dataset", "check_access", "query_dataset", "aggregate_counts"} <= asyncio.run(run())


def test_query_returns_only_permitted_columns(fresh_db):
    out = call("query_dataset", {"role": "internal_researcher", "purpose": "safety_analysis",
                                 "dataset": "ae_anon", "columns": ["USUBJID", "AEDECOD"], "limit": 3})
    assert out["status"] == "permit" and len(out["rows"]) == 3
    assert set(out["rows"][0]) == {"USUBJID", "AEDECOD"}


def test_query_refused_for_sensitive_column_and_logged(fresh_db):
    out = call("query_dataset", {"role": "internal_researcher", "purpose": "efficacy_research",
                                 "dataset": "dm_anon", "columns": ["AGEGR", "RACE"]})
    assert out["status"] == "needs_review"
    events = [json.loads(line)["event"] for line in fresh_db.read_text().splitlines()]
    assert "query_refused" in events


def test_external_gets_aggregates_with_small_cells_suppressed():
    out = call("aggregate_counts", {"role": "external_researcher", "purpose": "approved_secondary_research",
                                    "dataset": "ae_anon", "group_by": ["AEDECOD", "AESEV"]})
    assert out["status"] == "permit"
    assert all(isinstance(r["n"], int) and r["n"] >= 5 or r["n"] == "<5" for r in out["rows"])


def test_external_row_level_query_refused():
    out = call("query_dataset", {"role": "external_researcher", "purpose": "approved_secondary_research",
                                 "dataset": "ae_anon", "columns": ["AEDECOD"]})
    assert out["status"] == "deny"


def test_sql_injection_in_column_name_is_blocked():
    with pytest.raises(ValueError):
        db.query("ae_anon", ["AEDECOD; DROP TABLE ae_anon"])
