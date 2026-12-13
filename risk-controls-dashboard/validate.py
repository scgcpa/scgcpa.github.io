"""Load the raw CSVs into SQLite, run the checks in checks.sql, and quarantine bad rows.

Writes:
  output/validation_summary.csv  one row per check: exceptions found, PASS or FAIL
  output/exceptions.csv          every exception with the record and the reason
  output/clean/*.csv             the tables with exception rows removed (what the dashboard uses)

Run:  python validate.py
"""
import re
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DATA, OUT = HERE / "data", HERE / "output"


def load(con: sqlite3.Connection) -> dict[str, pd.DataFrame]:
    """Load every CSV in data/ into SQLite and return them as DataFrames."""
    tables = {}
    for f in sorted(DATA.glob("*.csv")):
        df = pd.read_csv(f)
        df.to_sql(f.stem, con, index=False)
        tables[f.stem] = df
    return tables


def parse_checks(sql: str) -> list[tuple[str, str, str]]:
    """Split checks.sql into (name, description, query) using the '-- check:' headers."""
    parts = re.split(r"^-- check: (.+?) \| (.+?)$", sql, flags=re.M)
    return [(parts[i].strip(), parts[i + 1].strip(), parts[i + 2].strip()) for i in range(1, len(parts), 3)]


def main() -> None:
    """Run all checks and write the summary, the exceptions, and the clean tables."""
    con = sqlite3.connect(":memory:")
    tables = load(con)
    summary, exceptions = [], []
    for name, desc, query in parse_checks((HERE / "checks.sql").read_text(encoding="utf-8")):
        rows = con.execute(query).fetchall()
        summary.append({"check": name, "description": desc, "exceptions": len(rows), "result": "FAIL" if rows else "PASS"})
        exceptions += [{"check": name, "record_id": r[0], "detail": r[1]} for r in rows]
    OUT.mkdir(exist_ok=True)
    pd.DataFrame(summary).to_csv(OUT / "validation_summary.csv", index=False)
    exc = pd.DataFrame(exceptions, columns=["check", "record_id", "detail"])
    exc.to_csv(OUT / "exceptions.csv", index=False)

    # Quarantine: drop flagged records, keep one copy of duplicated issues.
    bad = set(exc.loc[exc["check"] != "duplicate_issue_id", "record_id"])
    clean = OUT / "clean"
    clean.mkdir(exist_ok=True)
    for name, df in tables.items():
        key = next((c for c in ("issue_id", "action_id", "control_id") if c in df.columns), None)
        if name == "fact_issues":
            df = df.drop_duplicates("issue_id")
        if name == "fact_actions":
            df = df[~df["action_id"].isin(bad) & ~df["issue_id"].isin(bad)]
        elif key:
            df = df[~df[key].isin(bad)]
        df.to_csv(clean / f"{name}.csv", index=False)

    width = max(len(s["check"]) for s in summary)
    for s in summary:
        print(f"{s['result']}  {s['check']:<{width}}  {s['exceptions']:>3}  {s['description']}")
    print(f"\n{len(exc)} exceptions written to output/exceptions.csv; clean tables in output/clean/")


if __name__ == "__main__":
    main()
