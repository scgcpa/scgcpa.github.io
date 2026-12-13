# Risk and Controls Dashboard (synthetic data)

A small, complete version of the reporting I build at work: issue management, corrective actions, and RCSA control testing, taken from a raw extract to a validated star schema to a self-service dashboard. All data is generated. No real bank, person, or record is represented.

Live version: the "Live demo" section of the site this folder sits in.

## Problem

Risk teams often report issues and controls from manual extracts, pivots, and slides. The numbers drift between versions, nobody checks the source data, and every business line asks for its own cut.

## Approach

| Step | File | What it does |
|---|---|---|
| 1. Generate | `generate_data.py` | Builds 640 issues, about 1,280 corrective actions, and 180 controls across 6 business lines over 24 months, as a star schema. A few rows are broken on purpose, like any real extract. |
| 2. Validate | `validate.py`, `checks.sql` | Loads the extract into SQLite and runs 8 SQL data quality checks. Writes a summary, an exception report, and clean tables with the bad rows quarantined. |
| 3. Model | `powerbi/model.md`, `powerbi/measures.dax` | Star-schema relationships, DAX measures, and a row-level security role so each business line owner sees only their own data. |
| 4. Publish | `build_site_data.py` | Computes the dashboard numbers with the same definitions as the DAX measures and writes `../demo-data.js` for the web page. |

## Result

- **Data quality:** the validation step catches 35 exceptions across 6 failing checks: duplicate IDs, issues closed before they opened, missing due dates, status and date conflicts, orphaned actions, and actions completed after their issue closed. The dashboard reads only the clean tables.
- **One definition per number:** open, past due, average days open, closed on time (last 12 months), and controls effective are defined once in `measures.dax` and mirrored in `build_site_data.py`, so the Power BI model and the web page reconcile.
- **Self-service by business line:** the web page's business line picker shows what each owner would see under the row-level security role.

## How to run

Python 3 with pandas and numpy.

```
python generate_data.py
python validate.py
python build_site_data.py
```

To build the Power BI version, load `output/clean/*.csv` into Power BI Desktop, set up the relationships in `powerbi/model.md`, and paste in the measures from `powerbi/measures.dax`.

## Files

```
generate_data.py        synthetic source data -> data/
checks.sql              data quality checks
validate.py             runs the checks -> output/
build_site_data.py      dashboard numbers -> ../demo-data.js
powerbi/model.md        tables, relationships, row-level security
powerbi/measures.dax    DAX measures
data/                   raw synthetic extract (with defects)
output/                 validation_summary.csv, exceptions.csv, clean/
```
