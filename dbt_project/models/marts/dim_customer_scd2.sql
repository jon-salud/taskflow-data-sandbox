SELECT
    history_id AS scd_key,
    workspace_id,
    plan_name,
    account_segment,
    STRPTIME(SUBSTR(effective_from, 1, 19), '%Y-%m-%dT%H:%M:%S') AS valid_from,
    COALESCE(
        STRPTIME(SUBSTR(effective_to, 1, 19), '%Y-%m-%dT%H:%M:%S'),
        TIMESTAMP '9999-12-31 00:00:00'
    ) AS valid_to,
    (effective_to IS NULL) AS is_current
FROM {{ source('taskflow_raw', 'customer_tier_history') }}
