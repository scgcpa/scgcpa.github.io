-- Data quality checks run by validate.py against the raw extract loaded into SQLite.
-- Each check starts with a "-- check: name | description" line and returns
-- record_id and detail for every exception. Zero rows means the check passed.

-- check: duplicate_issue_id | Issue ID appears more than once
SELECT issue_id AS record_id, 'appears ' || COUNT(*) || ' times' AS detail
FROM fact_issues GROUP BY issue_id HAVING COUNT(*) > 1;

-- check: closed_before_opened | Close date is earlier than open date
SELECT issue_id, 'opened ' || opened_date || ', closed ' || closed_date
FROM fact_issues WHERE closed_date IS NOT NULL AND closed_date < opened_date;

-- check: missing_due_date | Issue has no due date, so past-due status cannot be measured
SELECT issue_id, 'severity ' || severity || ', opened ' || opened_date
FROM fact_issues WHERE due_date IS NULL;

-- check: closed_without_close_date | Status is Closed but there is no close date
SELECT issue_id, 'status Closed, close date blank'
FROM fact_issues WHERE status = 'Closed' AND closed_date IS NULL;

-- check: open_with_close_date | Status is Open but a close date exists
SELECT issue_id, 'status Open, closed ' || closed_date
FROM fact_issues WHERE status = 'Open' AND closed_date IS NOT NULL;

-- check: orphan_action | Corrective action points to an issue that does not exist
SELECT a.action_id, 'issue ' || a.issue_id || ' not found'
FROM fact_actions a LEFT JOIN (SELECT DISTINCT issue_id FROM fact_issues) i ON a.issue_id = i.issue_id
WHERE i.issue_id IS NULL;

-- check: unknown_business_line | Issue or control maps to no business line
SELECT issue_id, 'business_line_id ' || business_line_id FROM fact_issues
WHERE business_line_id NOT IN (SELECT business_line_id FROM dim_business_line)
UNION ALL
SELECT control_id, 'business_line_id ' || business_line_id FROM fact_controls
WHERE business_line_id NOT IN (SELECT business_line_id FROM dim_business_line);

-- check: action_after_issue_closed | Action completed after its issue was closed
SELECT a.action_id, 'action done ' || a.completed_date || ', issue closed ' || i.closed_date
FROM fact_actions a JOIN fact_issues i ON a.issue_id = i.issue_id
WHERE a.completed_date IS NOT NULL AND i.closed_date IS NOT NULL AND a.completed_date > i.closed_date;
