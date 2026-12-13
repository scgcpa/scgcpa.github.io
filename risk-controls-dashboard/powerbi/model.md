# Power BI model

A star schema built from `output/clean/*.csv` (the validated tables, not the raw extract).

## Tables

| Table | Type | Grain | Key |
|---|---|---|---|
| fact_issues | Fact | One row per issue | issue_id |
| fact_actions | Fact | One row per corrective action | action_id |
| fact_controls | Fact | One row per control, latest test | control_id |
| dim_business_line | Dimension | One row per business line | business_line_id |
| dim_risk_category | Dimension | One row per risk category | category_id |
| dim_source | Dimension | Who raised the issue | source_id |
| dim_date | Dimension | One row per day | date |
| security_user_access | Security | User to business line | user_email, business_line_id |

`dim_date` is a calculated table:

```
dim_date = ADDCOLUMNS ( CALENDAR ( DATE ( 2024, 12, 1 ), DATE ( 2026, 12, 31 ) ),
    "Month", FORMAT ( [Date], "YYYY-MM" ) )
```

## Relationships (all single direction, dimension to fact)

| From | To | Cardinality | Active |
|---|---|---|---|
| dim_business_line[business_line_id] | fact_issues[business_line_id] | 1 to many | Yes |
| dim_business_line[business_line_id] | fact_controls[business_line_id] | 1 to many | Yes |
| dim_risk_category[category_id] | fact_issues[category_id] | 1 to many | Yes |
| dim_risk_category[category_id] | fact_controls[category_id] | 1 to many | Yes |
| dim_source[source_id] | fact_issues[source_id] | 1 to many | Yes |
| fact_issues[issue_id] | fact_actions[issue_id] | 1 to many | Yes |
| dim_date[date] | fact_issues[opened_date] | 1 to many | Yes |
| dim_date[date] | fact_issues[closed_date] | 1 to many | No (used by `Issues Closed` through USERELATIONSHIP) |
| security_user_access[business_line_id] | dim_business_line[business_line_id] | many to 1 | Yes, filters both ways, security filter on |

## Row-level security

Role **Business Line Owner**, filter on `security_user_access`:

```
[user_email] = USERPRINCIPALNAME ()
```

A business line owner sees only their own line's issues, actions and controls. The risk lead's account maps to every line and sees the whole firm. In the web demo, the business line picker shows what each owner would see.

## Measures

All in `measures.dax`. The web demo computes the same definitions in `build_site_data.py`, so every number on the site can be reconciled to a DAX measure.
