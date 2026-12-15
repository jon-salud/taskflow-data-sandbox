SELECT
    user_id,
    display_alias,
    email_token,
    phone_last4,
    tax_token,
    subnet_24
FROM {{ source('taskflow_raw', 'safe_users') }}
