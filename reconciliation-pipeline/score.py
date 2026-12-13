"""Score the reconciliation against the answer key written by generate_data.py.

A line counts as correct only if it lands in the right category AND, for matches,
with the right partner. reconcile.py never reads the answer key.

Run:  python score.py      (after reconcile.py; writes output/score.json)
"""
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent


def truth_table() -> dict[str, tuple[str, str]]:
    """line_id -> (category, partner) from the answer key."""
    key = pd.read_csv(HERE / "data" / "answer_key.csv")
    t = {}
    for r in key.to_dict("records"):
        kind, _, partner = r["truth"].partition(":")
        t[r["line_id"]] = (kind, partner)
    # A bank line whose GL partner had its amount transposed belongs to that amount-difference pair.
    for lid, (kind, partner) in list(t.items()):
        if kind == "match" and t.get(partner, ("",))[0] == "transposition":
            t[lid] = ("transposition", partner)
    return t


def predicted() -> dict[str, tuple[str, str]]:
    """line_id -> (category, partner) from reconcile.py's results."""
    p = {}
    for side, id_col in (("gl", "gl_id"), ("bank", "bank_id")):
        df = pd.read_csv(HERE / "output" / f"{side}_result.csv", dtype=str).fillna("")
        for r in df.to_dict("records"):
            lid, st, partner, batch = r[id_col], r["status"], r["partner"], r["pass"].startswith("3")
            if st == "matched" and batch:
                p[lid] = ("batch", partner if side == "gl" else lid)
            elif st == "matched":
                p[lid] = ("match", partner)
            elif st == "amount_difference":
                p[lid] = ("transposition", partner)
            elif st == "payment_in_transit":
                p[lid] = ("ach_in_transit", "")
            else:
                p[lid] = (st, "")
    return p


def main() -> None:
    """Compare every line and write the score."""
    t, p = truth_table(), predicted()
    wrong = [(lid, t[lid], p.get(lid, ("missing", ""))) for lid in t if p.get(lid) != t[lid]]
    score = {"lines": len(t), "correct": len(t) - len(wrong), "accuracy": round((len(t) - len(wrong)) / len(t), 4),
             "wrong": [{"line_id": w[0], "expected": list(w[1]), "got": list(w[2])} for w in wrong]}
    (HERE / "output" / "score.json").write_text(json.dumps(score, indent=2), encoding="utf-8")
    print(f"{score['correct']} of {score['lines']} lines correct ({score['accuracy']:.1%})")
    for w in score["wrong"][:20]:
        print("  WRONG", w)


if __name__ == "__main__":
    main()
