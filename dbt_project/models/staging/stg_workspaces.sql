SELECT
    workspace_id,
    owner_user_id,
    workspace_name,
    tier,
    country_code,
    STRPTIME(SUBSTR(created_at, 1, 19), '%Y-%m-%dT%H:%M:%S') AS created_at_utc
FROM {{ source('taskflow_raw', 'workspaces') }}
