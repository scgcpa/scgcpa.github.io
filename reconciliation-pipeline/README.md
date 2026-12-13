# Bank Reconciliation Pipeline (synthetic data)

Automates a month-end cash reconciliation: the general ledger cash account against the bank statement. Routine lines match automatically. Every line that does not match gets a reason and a next step, and the bank reconciliation has to tie to zero. All data is generated. No real company, bank, or person is represented.

Live version: the "bank reconciliation" demo on the site this folder sits in.

## Problem

Reconciling cash by hand means ticking hundreds of lines between two reports every month. The real work, finding the few items that matter, gets buried under the routine matches. And a reconciliation that does not tie to zero is not done.

## Approach

| Step | File | What it does |
|---|---|---|
| 1. Generate | `generate_data.py` | One month of cash activity: customer receipts deposited in daily batches, incoming wires, ACH payments, and checks. The GL and the bank drift apart the way they do in real life: timing differences, bank-only fees and interest, a returned NSF check, two transposed check amounts, and one duplicate posting. Writes an answer key with the truth for every line. |
| 2. Match | `match_checks.sql`, `reconcile.py` | Three passes, most certain first: check number (in SQL), then amount within a 3-day date window, then a day's receipts summed against one bank deposit. |
| 3. Explain | `reconcile.py` | Every leftover line gets a reason and an action: outstanding check, deposit in transit, bank-only item to book, amount difference to correct, duplicate to reverse, or no known reason (research it). |
| 4. Tie out | `reconcile.py` | Builds the bank reconciliation: adjusted bank balance against adjusted book balance. The difference must be 0.00. |
| 5. Score | `score.py`, `run_tests.py` | Checks every line against the answer key, which the matcher never reads. `run_tests.py` repeats the whole thing on 10 freshly generated months. |
| 6. Publish | `build_site_data.py` | Writes the numbers the website shows to `../recon-data.js`. |

## Result

On the default month (November 2026): 334 of 371 GL lines and 223 of 247 bank lines match automatically. The other 59 lines each get a reason and a next step. The bank reconciliation ties to 0.00.

Against the answer key, every line lands in the right category with the right partner: 618 of 618 this month, and 6,309 of 6,309 across 10 test months, all reconciled to zero.

That result is on generated data with known kinds of breaks. Real data has messier cases. Those fall into "no match, no known reason" for a person to review, instead of being forced into a match.

## How to run

Python 3 with pandas and numpy.

```
python generate_data.py        # optional: a seed, e.g. python generate_data.py 7
python reconcile.py
python score.py
python run_tests.py
python build_site_data.py
```

## Outputs

```
output/matches.csv          every automatic match and the pass that made it
output/exceptions.csv       every unmatched line with its reason and next step
output/bank_rec.csv         the bank reconciliation
output/score.json           this month's result against the answer key
output/test_runs.json       results for the 10 test months
```
