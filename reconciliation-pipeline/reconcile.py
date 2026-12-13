"""Reconcile the cash GL to the bank statement for one month.

Matching runs in passes, most certain first, and every line ends either matched or
classified with a reason and a next step:

  1. Check number  (SQL)   GL check reference = bank check number. Amount differences are flagged.
  2. Amount and date       Same amount, bank date 0 to 3 days after the GL date, closest date wins.
  3. Batched deposits      A day's GL receipts summed against one bank deposit, 0 to 3 days later.
  Then: duplicates, timing items, bank-only items, and anything left to investigate.

Writes output/matches.csv, output/exceptions.csv, output/bank_rec.csv, output/summary.json.

Run:  python reconcile.py
"""
import json
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DATA, OUT = HERE / "data", HERE / "output"
MONTH_END = pd.Timestamp("2026-11-30")
DATE_WINDOW = 3          # days a bank posting may lag the GL
TIMING_DAYS = 2          # GL items in the last N business days that have not cleared are timing items
BANK_ITEM_WORDS = {"SERVICE CHARGE": "Bank service charge", "WIRE FEE": "Wire fee", "INTEREST": "Interest earned",
                   "RETURNED ITEM": "Returned customer check (NSF)", "NSF FEE": "NSF fee"}


def load() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Read the GL, the bank statement, and the ending balances."""
    gl = pd.read_csv(DATA / "gl_cash.csv", parse_dates=["post_date"], dtype={"reference": str}).fillna({"reference": ""})
    bank = pd.read_csv(DATA / "bank_statement.csv", parse_dates=["bank_date"])
    bal = pd.read_csv(DATA / "balances.csv").set_index("source")["ending_cents"].to_dict()
    for df in (gl, bank):
        df["amount_cents"] = df["amount_cents"].astype(int)
        df["status"], df["pass"], df["partner"] = "open", "", ""
    return gl, bank, bal


def link(gl: pd.DataFrame, bank: pd.DataFrame, g_ids, b_id: str, pass_name: str, status: str = "matched") -> None:
    """Mark GL lines and one bank line as matched to each other."""
    g_ids = [g_ids] if isinstance(g_ids, str) else list(g_ids)
    gl.loc[gl["gl_id"].isin(g_ids), ["status", "pass", "partner"]] = [status, pass_name, b_id]
    bank.loc[bank["bank_id"] == b_id, ["status", "pass", "partner"]] = [status, pass_name, ",".join(g_ids)]


def pass_checks(gl: pd.DataFrame, bank: pd.DataFrame) -> None:
    """Pass 1 in SQL: check number matches; differing amounts become amount exceptions."""
    con = sqlite3.connect(":memory:")
    gl[["gl_id", "reference", "amount_cents"]].to_sql("gl", con, index=False)
    bank[["bank_id", "description", "amount_cents"]].to_sql("bank", con, index=False)
    for r in con.execute((HERE / "match_checks.sql").read_text(encoding="utf-8")).fetchall():
        g_id, b_id, g_amt, b_amt = r
        link(gl, bank, g_id, b_id, "1. Check number", "matched" if g_amt == b_amt else "amount_difference")


def pass_amount_date(gl: pd.DataFrame, bank: pd.DataFrame) -> None:
    """Pass 2: one to one on amount, bank date 0 to DATE_WINDOW days after the GL date, closest first."""
    g = gl[gl["status"] == "open"][["gl_id", "post_date", "amount_cents"]]
    b = bank[bank["status"] == "open"][["bank_id", "bank_date", "amount_cents"]]
    pairs = g.merge(b, on="amount_cents")
    pairs["gap"] = (pairs["bank_date"] - pairs["post_date"]).dt.days
    pairs = pairs[(pairs["gap"] >= 0) & (pairs["gap"] <= DATE_WINDOW)].sort_values(["gap", "gl_id"])
    used_g, used_b = set(), set()
    for p in pairs.itertuples():
        if p.gl_id not in used_g and p.bank_id not in used_b:
            used_g.add(p.gl_id); used_b.add(p.bank_id)
            link(gl, bank, p.gl_id, p.bank_id, "2. Amount and date")


def pass_batches(gl: pd.DataFrame, bank: pd.DataFrame) -> None:
    """Pass 3: a day's open GL receipts, summed, against one open bank deposit."""
    rec = gl[(gl["status"] == "open") & gl["description"].str.startswith("RECEIPT")]
    deps = bank[(bank["status"] == "open") & bank["description"].str.startswith("DEPOSIT")]
    for day, grp in rec.groupby("post_date"):
        hit = deps[(deps["amount_cents"] == grp["amount_cents"].sum())
                   & ((deps["bank_date"] - day).dt.days.between(0, DATE_WINDOW))
                   & (bank.set_index("bank_id").loc[deps["bank_id"], "status"].values == "open")]
        if len(hit):
            link(gl, bank, grp["gl_id"], hit.iloc[0]["bank_id"], "3. Batched deposit")


def classify_leftovers(gl: pd.DataFrame, bank: pd.DataFrame) -> None:
    """Give every unmatched line a reason: duplicate, timing, bank-only item, or investigate."""
    last_days = pd.bdate_range(end=MONTH_END, periods=TIMING_DAYS)
    matched = gl[gl["status"] == "matched"]
    sig = set(zip(matched["post_date"], matched["amount_cents"], matched["description"]))
    for i, r in gl[gl["status"] == "open"].iterrows():
        if (r["post_date"], r["amount_cents"], r["description"]) in sig:
            gl.at[i, "status"] = "duplicate_posting"
        elif r["reference"].startswith("CHK"):
            gl.at[i, "status"] = "outstanding_check"
        elif r["description"].startswith("RECEIPT") and r["post_date"] in last_days:
            gl.at[i, "status"] = "deposit_in_transit"
        elif r["description"].startswith("ACH") and r["post_date"] in last_days:
            gl.at[i, "status"] = "payment_in_transit"
        else:
            gl.at[i, "status"] = "investigate"
    for i, r in bank[bank["status"] == "open"].iterrows():
        kind = next((v for k, v in BANK_ITEM_WORDS.items() if k in r["description"]), None)
        bank.at[i, "status"] = "bank_item" if kind else "investigate"
        bank.at[i, "pass"] = kind or ""


def bank_rec(gl: pd.DataFrame, bank: pd.DataFrame, bal: dict) -> pd.DataFrame:
    """Build the bank reconciliation. The adjusted bank and book balances must agree."""
    s = lambda df, st: int(df.loc[df["status"] == st, "amount_cents"].sum())
    diff_pairs = gl[gl["status"] == "amount_difference"].merge(bank[["bank_id", "amount_cents"]], left_on="partner", right_on="bank_id", suffixes=("_gl", "_bank"))
    transposition = int((diff_pairs["amount_cents_bank"] - diff_pairs["amount_cents_gl"]).sum())
    items = bank[bank["status"] == "bank_item"].groupby("pass")["amount_cents"].sum()
    rows = [("Bank", "Balance per bank statement", bal["bank"]),
            ("Bank", "Add: deposits in transit", s(gl, "deposit_in_transit")),
            ("Bank", "Less: outstanding checks", s(gl, "outstanding_check")),
            ("Bank", "Less: payments in transit", s(gl, "payment_in_transit"))]
    adj_bank = sum(r[2] for r in rows)
    rows.append(("Bank", "Adjusted bank balance", adj_bank))
    book = [("Books", "Balance per general ledger", bal["gl"])]
    book += [("Books", f"{'Add' if v > 0 else 'Less'}: {k if k.split()[0].isupper() else k[0].lower() + k[1:]}", int(v)) for k, v in items.items()]
    book += [("Books", "Correct: check amounts posted wrong (transposed digits)", transposition),
             ("Books", "Reverse: duplicate posting", -s(gl, "duplicate_posting"))]
    adj_book = sum(r[2] for r in book)
    book.append(("Books", "Adjusted book balance", adj_book))
    df = pd.DataFrame(rows + book + [("Check", "Difference", adj_bank - adj_book)], columns=["section", "line", "amount_cents"])
    return df[(df["amount_cents"] != 0) | df["line"].str.startswith(("Adjusted", "Balance", "Difference"))]


ACTIONS = {
    "amount_difference": "Correct the GL check amount to the cleared amount",
    "duplicate_posting": "Reverse the duplicate GL entry",
    "outstanding_check": "None. Should clear next month; follow up if older than 90 days",
    "deposit_in_transit": "None. Confirm it clears in the first days of next month",
    "payment_in_transit": "None. Confirm it clears in the first days of next month",
    "bank_item": "Book a journal entry for the bank-only item",
    "investigate": "Research: no match and no known reason",
}


def main() -> None:
    """Run every pass, then write matches, exceptions, the bank rec, and a summary."""
    gl, bank, bal = load()
    pass_checks(gl, bank)
    pass_amount_date(gl, bank)
    pass_batches(gl, bank)
    classify_leftovers(gl, bank)
    OUT.mkdir(exist_ok=True)

    m = gl[gl["status"].isin(["matched"])][["gl_id", "partner", "pass", "post_date", "amount_cents"]]
    m.rename(columns={"partner": "bank_id"}).to_csv(OUT / "matches.csv", index=False, date_format="%Y-%m-%d")
    exc = pd.concat([
        gl[~gl["status"].isin(["matched"])].assign(side="GL").rename(columns={"gl_id": "line_id", "post_date": "date"}),
        bank[bank["status"].isin(["bank_item", "investigate"])].assign(side="Bank").rename(columns={"bank_id": "line_id", "bank_date": "date"}),
    ])[["side", "line_id", "date", "amount_cents", "description", "status"]]
    exc["action"] = exc["status"].map(ACTIONS)
    exc.to_csv(OUT / "exceptions.csv", index=False, date_format="%Y-%m-%d")
    rec = bank_rec(gl, bank, bal)
    rec.to_csv(OUT / "bank_rec.csv", index=False)
    gl.to_csv(OUT / "gl_result.csv", index=False, date_format="%Y-%m-%d")
    bank.to_csv(OUT / "bank_result.csv", index=False, date_format="%Y-%m-%d")

    by_pass = bank[bank["status"] == "matched"].groupby("pass").size().to_dict()
    gl_by_pass = gl[gl["status"] == "matched"].groupby("pass").size().to_dict()
    diff = int(rec.loc[rec["line"] == "Difference", "amount_cents"].iloc[0])
    summary = {"gl_lines": len(gl), "bank_lines": len(bank),
               "gl_matched": int((gl["status"] == "matched").sum()), "bank_matched": int((bank["status"] == "matched").sum()),
               "gl_by_pass": gl_by_pass, "bank_by_pass": by_pass, "difference_cents": diff}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"GL lines {len(gl)}, bank lines {len(bank)}")
    for p, n in sorted(gl_by_pass.items()):
        print(f"  {p:<20} {n:>4} GL lines  {by_pass.get(p, 0):>4} bank lines")
    print(exc.groupby(["side", "status"]).agg(lines=("line_id", "size"), dollars=("amount_cents", lambda s: s.sum() / 100)).to_string())
    print(rec.assign(amount=rec["amount_cents"] / 100)[["section", "line", "amount"]].to_string(index=False))
    print("RECONCILED" if diff == 0 else f"NOT RECONCILED: difference {diff / 100:,.2f}")


if __name__ == "__main__":
    main()
