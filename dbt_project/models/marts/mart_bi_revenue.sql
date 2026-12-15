WITH paid AS (
    SELECT
        billing_period,
        SUM(amount_cents) AS gross_revenue_cents
    FROM {{ ref('fct_invoices') }}
    WHERE status = 'paid'
    GROUP BY billing_period
),
refunds AS (
    SELECT
        CAST(DATE_TRUNC('month', STRPTIME(SUBSTR(refunded_at, 1, 19), '%Y-%m-%dT%H:%M:%S')) AS DATE) AS billing_period,
        SUM(refund_cents) AS refund_cents
    FROM {{ source('taskflow_raw', 'refunds') }}
    GROUP BY 1
)
SELECT
    p.billing_period,
    p.gross_revenue_cents,
    COALESCE(r.refund_cents, 0) AS refund_cents,
    p.gross_revenue_cents - COALESCE(r.refund_cents, 0) AS net_revenue_cents
FROM paid p
LEFT JOIN refunds r ON r.billing_period = p.billing_period
ORDER BY p.billing_period
