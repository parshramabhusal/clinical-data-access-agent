"""Build and query a small synthetic SQLite test database.

All data is synthetic. Queries are read-only and use a column allow-list from the
policy decision, so a caller can never select a column the policy did not permit.
"""
from __future__ import annotations

import random
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "clinical_test.db"

TABLE_COLUMNS = {
    "dm_anon": ["USUBJID", "AGEGR", "SEX", "RACE", "REGION", "ARMCD"],
    "ae_anon": ["USUBJID", "AEDECOD", "AESEV", "AESTDY"],
    "lb_anon": ["USUBJID", "LBTESTCD", "LBORRES", "LBORRESU", "VISITNUM"],
    "dm_raw": ["SUBJID", "INVNAM", "BRTHDTC", "AGE", "SEX", "RACE", "COUNTRY", "ARMCD"],
}


def build(path: Path = DB_PATH, n: int = 400, seed: int = 11) -> Path:
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    for table, cols in TABLE_COLUMNS.items():
        con.execute(f"CREATE TABLE {table} ({', '.join(c + ' TEXT' for c in cols)})")
    regions = {"CAN": "North America", "USA": "North America", "DEU": "Europe", "JPN": "Asia-Pacific"}
    for i in range(1, n + 1):
        age = rng.randint(19, 85)
        agegr = "18-44" if age <= 44 else "45-64" if age <= 64 else "65+"
        sex, race = rng.choice("MF"), rng.choice(["WHITE", "ASIAN", "BLACK OR AFRICAN AMERICAN"])
        country, arm = rng.choice(list(regions)), rng.choice(["PBO", "DRUGA"])
        pid = f"SUBJ-{rng.getrandbits(48):012X}"
        con.execute("INSERT INTO dm_anon VALUES (?,?,?,?,?,?)", (pid, agegr, sex, race, regions[country], arm))
        con.execute("INSERT INTO dm_raw VALUES (?,?,?,?,?,?,?,?)",
                    (f"{i:04d}", rng.choice(["Dr. A. Rivera", "Dr. B. Okafor"]), f"{2024 - age}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}",
                     str(age), sex, race, country, arm))
        for _ in range(rng.randint(0, 3)):
            con.execute("INSERT INTO ae_anon VALUES (?,?,?,?)",
                        (pid, rng.choice(["Headache", "Nausea", "Fatigue", "Rash"]), rng.choice(["MILD", "MODERATE", "SEVERE"]), str(rng.randint(1, 90))))
        for visit in (1, 2, 3):
            for code, unit, lo, hi in [("ALT", "U/L", 7, 56), ("HGB", "g/dL", 12, 17)]:
                con.execute("INSERT INTO lb_anon VALUES (?,?,?,?,?)", (pid, code, str(round(rng.uniform(lo, hi), 1)), unit, str(visit)))
    con.commit()
    con.close()
    return path


def query(dataset: str, columns: list[str], limit: int = 100, path: Path = DB_PATH) -> list[dict]:
    """Read-only SELECT of only the given columns. Table and column names are checked
    against a fixed allow-list, never inserted from free text."""
    if dataset not in TABLE_COLUMNS:
        raise ValueError(f"Unknown dataset {dataset!r}")
    bad = [c for c in columns if c not in TABLE_COLUMNS[dataset]]
    if bad:
        raise ValueError(f"Columns not in {dataset}: {bad}")
    limit = max(1, min(int(limit), 1000))
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)  # read-only connection
    con.row_factory = sqlite3.Row
    try:
        cols = ", ".join(f'"{c}"' for c in columns)
        rows = con.execute(f"SELECT {cols} FROM {dataset} LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def aggregate(dataset: str, group_by: list[str], path: Path = DB_PATH, min_cell: int = 5) -> list[dict]:
    """Counts by group, with small cells (fewer than min_cell subjects) suppressed."""
    if dataset not in TABLE_COLUMNS or any(c not in TABLE_COLUMNS[dataset] for c in group_by):
        raise ValueError("Invalid dataset or group_by columns")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        cols = ", ".join(f'"{c}"' for c in group_by)
        rows = con.execute(f"SELECT {cols}, COUNT(*) AS n FROM {dataset} GROUP BY {cols}").fetchall()
        return [dict(r) if r["n"] >= min_cell else {**{c: r[c] for c in group_by}, "n": f"<{min_cell}"} for r in rows]
    finally:
        con.close()
