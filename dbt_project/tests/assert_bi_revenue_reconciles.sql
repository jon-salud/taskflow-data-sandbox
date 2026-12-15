-- Singular dbt test: exact-cent BI revenue reconciliation against raw paid invoices
WITH raw_paid AS (
    SELECT
        CAST(billing_period AS DATE) AS billing_period,
        SUM(amount_cents) AS expected_gross_cents
    FROM {{ source('taskflow_raw', 'invoices') }}
    WHERE status = 'paid'
    GROUP BY 1
)
SELECT
    m.billing_period,
    m.gross_revenue_cents,
    r.expected_gross_cents
FROM {{ ref('mart_bi_revenue') }} m
FULL OUTER JOIN raw_paid r
  ON r.billing_period = m.billing_period
WHERE COALESCE(m.gross_revenue_cents, -1) <> COALESCE(r.expected_gross_cents, -1)
