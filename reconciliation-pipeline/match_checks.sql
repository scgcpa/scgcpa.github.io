-- Pass 1: match checks on check number.
-- GL reference looks like 'CHK 4123'; the bank description looks like 'CHECK 4123'.
-- Returns every GL/bank pair that shares a check number, with both amounts, so the
-- caller can split exact matches from amount differences (often transposed digits).
SELECT g.gl_id,
       b.bank_id,
       g.amount_cents AS gl_cents,
       b.amount_cents AS bank_cents
FROM gl g
JOIN bank b
  ON b.description = 'CHECK ' || substr(g.reference, 5)
WHERE g.reference LIKE 'CHK %';
