-- Singular dbt test: fail if any workspace has overlapping SCD2 validity windows
SELECT
    a.workspace_id,
    a.scd_key AS scd_key_a,
    b.scd_key AS scd_key_b
FROM {{ ref('dim_customer_scd2') }} a
JOIN {{ ref('dim_customer_scd2') }} b
  ON a.workspace_id = b.workspace_id
 AND a.scd_key < b.scd_key
 AND a.valid_from < b.valid_to
 AND b.valid_from < a.valid_to
