"""Generate synthetic issue-management and RCSA data as a small star schema.

Everything here is made up. No real bank, person, or record is represented.
A handful of rows are deliberately broken so validate.py has something to catch,
the way real source extracts always do.

Run:  python generate_data.py        (writes CSVs to data/)
"""
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 2026
AS_OF = pd.Timestamp("2026-11-30")
START = pd.Timestamp("2024-12-01")
N_ISSUES = 640
N_CONTROLS = 180
OUT = Path(__file__).resolve().parent / "data"

BUSINESS_LINES = ["Retail Banking", "Commercial Lending", "Wealth Management", "Treasury", "Operations", "Technology"]
BL_WEIGHT = [0.24, 0.18, 0.12, 0.10, 0.20, 0.16]
CATEGORIES = ["Operational", "Compliance", "Technology", "Third Party", "Financial Reporting"]
SOURCES = ["Self-identified", "Internal Audit", "Second Line Review", "Regulatory Exam"]
SOURCE_WEIGHT = [0.45, 0.25, 0.20, 0.10]
SEVERITIES = ["High", "Medium", "Low"]
SEV_WEIGHT = [0.15, 0.45, 0.40]
DAYS_TO_DUE = {"High": 90, "Medium": 120, "Low": 180}
MEDIAN_DAYS_TO_CLOSE = {"High": 75, "Medium": 100, "Low": 140}


def make_dims() -> dict[str, pd.DataFrame]:
    """Dimension tables: business line, risk category, issue source."""
    return {
        "dim_business_line": pd.DataFrame({"business_line_id": range(1, len(BUSINESS_LINES) + 1), "business_line": BUSINESS_LINES}),
        "dim_risk_category": pd.DataFrame({"category_id": range(1, len(CATEGORIES) + 1), "category": CATEGORIES}),
        "dim_source": pd.DataFrame({"source_id": range(1, len(SOURCES) + 1), "source": SOURCES}),
    }


def make_issues(rng: np.random.Generator) -> pd.DataFrame:
    """Fact table of issues with open, due, and close dates."""
    span = (AS_OF - START).days
    # Slight upward trend in volume over time.
    opened = START + pd.to_timedelta(np.sort((rng.beta(1.2, 1.0, N_ISSUES) * span).astype(int)), unit="D")
    sev = rng.choice(SEVERITIES, N_ISSUES, p=SEV_WEIGHT)
    due = opened + pd.to_timedelta([DAYS_TO_DUE[s] for s in sev], unit="D")
    days_to_close = np.array([rng.lognormal(np.log(MEDIAN_DAYS_TO_CLOSE[s]), 0.45) for s in sev]).astype(int) + 5
    closed = opened + pd.to_timedelta(days_to_close, unit="D")
    closed = pd.Series(closed).where(closed <= AS_OF)  # not closed yet as of the reporting date
    df = pd.DataFrame({
        "issue_id": [f"ISS-{i:05d}" for i in range(1, N_ISSUES + 1)],
        "business_line_id": rng.choice(range(1, len(BUSINESS_LINES) + 1), N_ISSUES, p=BL_WEIGHT),
        "category_id": rng.integers(1, len(CATEGORIES) + 1, N_ISSUES),
        "source_id": rng.choice(range(1, len(SOURCES) + 1), N_ISSUES, p=SOURCE_WEIGHT),
        "severity": sev,
        "opened_date": opened,
        "due_date": due,
        "closed_date": closed.values,
    })
    df["status"] = np.where(df["closed_date"].notna(), "Closed", "Open")
    return df


def make_actions(rng: np.random.Generator, issues: pd.DataFrame) -> pd.DataFrame:
    """Corrective actions, one to three per issue."""
    rows = []
    n = 0
    for iss in issues.itertuples():
        for _ in range(rng.integers(1, 4)):
            n += 1
            due = iss.opened_date + pd.Timedelta(days=int(rng.integers(30, (iss.due_date - iss.opened_date).days + 1)))
            done = due + pd.Timedelta(days=int(rng.normal(-5, 20)))
            if pd.notna(iss.closed_date):
                done = min(done, iss.closed_date)
            elif done > AS_OF or rng.random() < 0.4:
                done = pd.NaT
            rows.append({"action_id": f"ACT-{n:05d}", "issue_id": iss.issue_id, "due_date": due, "completed_date": done})
    df = pd.DataFrame(rows)
    df["status"] = np.where(df["completed_date"].notna(), "Complete", "Open")
    return df


def make_controls(rng: np.random.Generator) -> pd.DataFrame:
    """RCSA control inventory with the latest test result."""
    results = ["Effective", "Needs Improvement", "Ineffective"]
    return pd.DataFrame({
        "control_id": [f"CTL-{i:04d}" for i in range(1, N_CONTROLS + 1)],
        "business_line_id": rng.choice(range(1, len(BUSINESS_LINES) + 1), N_CONTROLS, p=BL_WEIGHT),
        "category_id": rng.integers(1, len(CATEGORIES) + 1, N_CONTROLS),
        "last_test_date": AS_OF - pd.to_timedelta(rng.integers(5, 400, N_CONTROLS), unit="D"),
        "test_result": rng.choice(results, N_CONTROLS, p=[0.74, 0.19, 0.07]),
    })


def make_user_access() -> pd.DataFrame:
    """Security table for row-level security: which user sees which business line."""
    rows = [{"user_email": "risk.lead@example.com", "business_line_id": b} for b in range(1, len(BUSINESS_LINES) + 1)]
    for b, name in enumerate(BUSINESS_LINES, 1):
        rows.append({"user_email": f"{name.lower().replace(' ', '.')}@example.com", "business_line_id": b})
    return pd.DataFrame(rows)


def inject_defects(rng: np.random.Generator, issues: pd.DataFrame, actions: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Break a few rows on purpose so the validation step has real exceptions to report."""
    issues = issues.copy()
    closed_idx = issues.index[issues["closed_date"].notna()]
    bad = rng.choice(closed_idx, 6, replace=False)
    issues.loc[bad, "closed_date"] = issues.loc[bad, "opened_date"] - pd.to_timedelta(rng.integers(3, 40, 6), unit="D")
    issues.loc[rng.choice(issues.index, 4, replace=False), "due_date"] = pd.NaT
    open_idx = issues.index[issues["status"] == "Open"]
    issues.loc[rng.choice(open_idx, 3, replace=False), "status"] = "Closed"  # closed with no close date
    issues = pd.concat([issues, issues.sample(2, random_state=SEED)], ignore_index=True)  # duplicate ids
    orphans = actions.sample(5, random_state=SEED).copy()
    orphans["action_id"] = [f"ACT-9{i:04d}" for i in range(5)]
    orphans["issue_id"] = [f"ISS-9{i:04d}" for i in range(5)]
    actions = pd.concat([actions, orphans], ignore_index=True)
    return issues, actions


def main() -> None:
    """Write every table to data/ as CSV."""
    rng = np.random.default_rng(SEED)
    OUT.mkdir(exist_ok=True)
    issues = make_issues(rng)
    actions = make_actions(rng, issues)
    issues, actions = inject_defects(rng, issues, actions)
    tables = {**make_dims(), "fact_issues": issues, "fact_actions": actions,
              "fact_controls": make_controls(rng), "security_user_access": make_user_access()}
    for name, df in tables.items():
        df.to_csv(OUT / f"{name}.csv", index=False, date_format="%Y-%m-%d")
        print(f"{name}: {len(df)} rows")


if __name__ == "__main__":
    main()
