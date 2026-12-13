"""Generate one month of synthetic cash activity: a general ledger extract and a bank statement.

The two sides are built from one set of true transactions, then pulled apart the way real
books and bank statements drift: batched deposits, timing differences, bank-only charges,
a returned check, transposed amounts, and a duplicate posting. An answer key records the
truth for every line so the matcher can be scored.

All data is made up. Amounts are stored in cents to avoid rounding drift.

Run:  python generate_data.py [seed]   (writes CSVs to data/; default seed 1130)
"""
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 1130
MONTH_START, MONTH_END = pd.Timestamp("2026-11-01"), pd.Timestamp("2026-11-30")
OPENING_CENTS = 25_000_000  # $250,000.00, agreed on both sides at Oct 31
OUT = Path(__file__).resolve().parent / "data"

VENDORS_ACH = ["PAYROLL ADP", "RENT PROPERTY MGMT", "UTILITY ELECTRIC CO", "INSURANCE PREMIUM", "SOFTWARE SUBSCRIPTION",
               "FREIGHT CARRIER", "PAYROLL TAXES IRS", "HEALTH PLAN", "TELECOM SERVICE", "EQUIPMENT LEASE"]
VENDORS_CHK = ["OFFICE SUPPLY CO", "JANITORIAL SVCS", "PRINT SHOP", "CONSULTING GROUP", "PARTS DISTRIBUTOR",
               "LANDSCAPING", "SECURITY SERVICES", "LEGAL SERVICES", "MAINTENANCE CO", "CATERING"]
CUSTOMERS = [f"CUSTOMER {c}" for c in "ABCDEFGHJKLMNPQRSTUVWXYZ"]


def business_days() -> pd.DatetimeIndex:
    """Weekdays in the month."""
    return pd.bdate_range(MONTH_START, MONTH_END)


def cents(rng: np.random.Generator, lo: float, hi: float, n: int) -> np.ndarray:
    """Random amounts in cents, log-uniform between lo and hi dollars."""
    return np.round(np.exp(rng.uniform(np.log(lo), np.log(hi), n)) * 100).astype(int)


def build(rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (gl, bank, answer_key)."""
    days = business_days()
    gl, bank, key = [], [], []

    def add_gl(gid, date, amt, desc, ref, truth):
        gl.append({"gl_id": gid, "post_date": date, "amount_cents": amt, "description": desc, "reference": ref})
        key.append({"side": "GL", "line_id": gid, "truth": truth})

    def add_bank(bid, date, amt, desc, truth):
        if date <= MONTH_END:
            bank.append({"bank_id": bid, "bank_date": date, "amount_cents": amt, "description": desc})
            key.append({"side": "BANK", "line_id": bid, "truth": truth})

    g = b = 0
    # Customer receipts: several a day, deposited together as one bank deposit (many-to-one).
    for d in days:
        n = int(rng.integers(3, 12))
        amts = cents(rng, 200, 15000, n)
        dep_date = d + pd.offsets.BDay(1 if d == days[-1] else int(rng.integers(0, 2)))  # last day's deposit lands in December
        in_transit = dep_date > MONTH_END
        b += 1
        bid = f"B{b:04d}"
        for a in amts:
            g += 1
            add_gl(f"G{g:04d}", d, int(a), f"RECEIPT {rng.choice(CUSTOMERS)}", f"RCPT-{g:05d}",
                   "deposit_in_transit" if in_transit else f"batch:{bid}")
        add_bank(bid, dep_date, int(amts.sum()), f"DEPOSIT {rng.integers(100000, 999999)}", f"batch:{bid}")

    # Incoming customer wires: one to one, same day.
    for d in rng.choice(days, 18):
        a = int(cents(rng, 5000, 60000, 1)[0])
        g += 1; b += 1
        add_gl(f"G{g:04d}", d, a, f"WIRE IN {rng.choice(CUSTOMERS)}", f"WIRE-{g:05d}", f"match:B{b:04d}")
        add_bank(f"B{b:04d}", d, a, "INCOMING WIRE", f"match:G{g:04d}")
        b += 1
        add_bank(f"B{b:04d}", d, -1500, "INCOMING WIRE FEE", "bank_item")  # $15.00 wire fee, bank only

    # ACH payments: one to one, bank posts same day or next business day.
    for d in days:
        for _ in range(int(rng.integers(3, 7))):
            v = rng.choice(VENDORS_ACH)
            a = -int(cents(rng, 300, 45000 if "PAYROLL" in v else 9000, 1)[0])
            bd = d + pd.offsets.BDay(int(rng.integers(0, 2)))
            g += 1
            if bd > MONTH_END:
                add_gl(f"G{g:04d}", d, a, f"ACH {v}", "", "ach_in_transit")
                continue
            b += 1
            add_gl(f"G{g:04d}", d, a, f"ACH {v}", "", f"match:B{b:04d}")
            add_bank(f"B{b:04d}", bd, a, f"ACH DEBIT {v}", f"match:G{g:04d}")

    # Checks: clear 2 to 12 days after issue; late ones are still outstanding at month end.
    chk = 4100
    for d in days:
        for _ in range(int(rng.integers(4, 9))):
            chk += 1
            a = -int(cents(rng, 80, 7500, 1)[0])
            clear = d + pd.Timedelta(days=int(rng.integers(2, 13)))
            g += 1
            if clear > MONTH_END:
                add_gl(f"G{g:04d}", d, a, f"CHECK {rng.choice(VENDORS_CHK)}", f"CHK {chk}", "outstanding_check")
                continue
            b += 1
            add_gl(f"G{g:04d}", d, a, f"CHECK {rng.choice(VENDORS_CHK)}", f"CHK {chk}", f"match:B{b:04d}")
            add_bank(f"B{b:04d}", clear, a, f"CHECK {chk}", f"match:G{g:04d}")

    # Bank-only items the books have not recorded yet.
    for desc, amt, day in [("MONTHLY SERVICE CHARGE", -4500, MONTH_END), ("INTEREST EARNED", 31247, MONTH_END),
                           ("RETURNED ITEM NSF", -185000, pd.Timestamp("2026-11-18")), ("NSF FEE", -3500, pd.Timestamp("2026-11-18"))]:
        b += 1
        add_bank(f"B{b:04d}", day, amt, desc, "bank_item")

    gl, bank, key = pd.DataFrame(gl), pd.DataFrame(bank), pd.DataFrame(key)

    # Book errors: transpose two cleared check amounts in the GL (1,254.00 posted as 1,245.00 style).
    cleared = gl[gl["reference"].str.startswith("CHK") & key.set_index("line_id").loc[gl["gl_id"], "truth"].str.startswith("match").values]
    for i in rng.choice(cleared.index, 2, replace=False):
        s = str(abs(gl.at[i, "amount_cents"]) // 100)
        j = next(k for k in range(len(s) - 1) if s[k] != s[k + 1])
        swapped = s[:j] + s[j + 1] + s[j] + s[j + 2:]
        gl.at[i, "amount_cents"] = -(int(swapped) * 100 + abs(gl.at[i, "amount_cents"]) % 100)
        key.loc[key["line_id"] == gl.at[i, "gl_id"], "truth"] = "transposition:" + key.loc[key["line_id"] == gl.at[i, "gl_id"], "truth"].iloc[0].split(":")[1]

    # Book error: one ACH posted twice in the GL.
    ach = gl[gl["description"].str.startswith("ACH") & key.set_index("line_id").loc[gl["gl_id"], "truth"].str.startswith("match").values]
    dup = gl.loc[rng.choice(ach.index)].copy()
    dup["gl_id"] = f"G{len(gl) + 1:04d}"
    gl = pd.concat([gl, dup.to_frame().T], ignore_index=True)
    key = pd.concat([key, pd.DataFrame([{"side": "GL", "line_id": dup["gl_id"], "truth": "duplicate_posting"}])], ignore_index=True)

    gl = gl.sort_values(["post_date", "gl_id"]).reset_index(drop=True)
    bank = bank.sort_values(["bank_date", "bank_id"]).reset_index(drop=True)
    return gl, bank, key


def main() -> None:
    """Write gl_cash.csv, bank_statement.csv, balances.csv and answer_key.csv."""
    import sys
    rng = np.random.default_rng(int(sys.argv[1]) if len(sys.argv) > 1 else SEED)
    gl, bank, key = build(rng)
    OUT.mkdir(exist_ok=True)
    gl.to_csv(OUT / "gl_cash.csv", index=False, date_format="%Y-%m-%d")
    bank.to_csv(OUT / "bank_statement.csv", index=False, date_format="%Y-%m-%d")
    key.to_csv(OUT / "answer_key.csv", index=False)
    pd.DataFrame([
        {"source": "bank", "opening_cents": OPENING_CENTS, "ending_cents": OPENING_CENTS + int(bank["amount_cents"].sum())},
        {"source": "gl", "opening_cents": OPENING_CENTS, "ending_cents": OPENING_CENTS + int(gl["amount_cents"].astype(int).sum())},
    ]).to_csv(OUT / "balances.csv", index=False)
    print(f"gl_cash: {len(gl)} lines, bank_statement: {len(bank)} lines")
    print(key["truth"].str.split(":").str[0].value_counts().to_string())


if __name__ == "__main__":
    main()
