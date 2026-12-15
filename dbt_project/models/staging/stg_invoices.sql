SELECT
    invoice_id,
    workspace_id,
    subscription_id,
    CAST(billing_period AS DATE) AS billing_period,
    STRPTIME(SUBSTR(issued_at, 1, 19), '%Y-%m-%dT%H:%M:%S') AS issued_at_utc,
    CAST(STRPTIME(SUBSTR(issued_at, 1, 19), '%Y-%m-%dT%H:%M:%S') AS DATE) AS issued_date_utc,
    amount_cents,
    currency,
    status,
    STRPTIME(SUBSTR(updated_at, 1, 19), '%Y-%m-%dT%H:%M:%S') AS updated_at_utc
FROM {{ source('taskflow_raw', 'invoices') }}
