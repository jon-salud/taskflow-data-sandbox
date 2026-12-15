SELECT
    i.invoice_id,
    i.workspace_id,
    i.subscription_id,
    i.billing_period,
    i.issued_date_utc,
    i.amount_cents,
    i.currency,
    i.status
FROM {{ ref('stg_invoices') }} i
