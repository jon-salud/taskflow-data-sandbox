-- Singular dbt test: fail if any workspace has more than one current SCD2 row
SELECT
    workspace_id,
    COUNT(*) AS current_row_count
FROM {{ ref('dim_customer_scd2') }}
WHERE is_current = TRUE
GROUP BY workspace_id
HAVING COUNT(*) <> 1
