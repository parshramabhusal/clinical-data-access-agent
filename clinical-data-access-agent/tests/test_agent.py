import asyncio
import json

from agent import triage as triage_module
from access import db


def test_triage_flows(tmp_path, monkeypatch):
    path = db.build(tmp_path / "t.db", n=150)
    orig_query, orig_agg = db.query, db.aggregate
    monkeypatch.setattr(db, "query", lambda ds, cols, limit=100, path=path: orig_query(ds, cols, limit, path))
    monkeypatch.setattr(db, "aggregate", lambda ds, gb, path=path, min_cell=5: orig_agg(ds, gb, path, min_cell))
    monkeypatch.setattr(triage_module, "PENDING", tmp_path / "pending")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    std = asyncio.run(triage_module.triage({"role": "internal_researcher", "purpose": "safety_analysis",
                                            "dataset": "ae_anon", "columns": ["USUBJID", "AEDECOD"]}))
    assert std["classification"] == "standard"

    ns = asyncio.run(triage_module.triage({"role": "external_researcher", "purpose": "approved_secondary_research",
                                           "dataset": "dm_anon", "columns": ["AGEGR", "RACE"]}))
    assert ns["classification"] == "non-standard"
    saved = json.loads((tmp_path / "pending" / f"{ns['request_id']}.json").read_text())
    assert saved["status"] == "PENDING_HUMAN_REVIEW"
    assert any(step["column"] == "RACE" for step in saved["proposed_plan"])

    ref = asyncio.run(triage_module.triage({"role": "external_researcher", "purpose": "approved_secondary_research",
                                            "dataset": "dm_raw", "columns": ["AGE"]}))
    assert ref["classification"] == "refused" and "dm_anon" in ref["suggestion"]
