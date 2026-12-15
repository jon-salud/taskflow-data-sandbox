"""T7 (R3): SCD Type 2 timeline integrity, late-arriving refunds, and exact-cent BI reconciliation."""

from __future__ import annotations

import sqlite3

import duckdb


def test_scd2_dim_has_no_overlaps_and_one_current_row_per_workspace(sandbox_env) -> None:
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    overlaps = dconn.execute(
        """
        SELECT a.workspace_id, a.scd_key, b.scd_key
        FROM mart.dim_customer_scd2 a
        JOIN mart.dim_customer_scd2 b
          ON a.workspace_id = b.workspace_id
         AND a.scd_key < b.scd_key
         AND a.valid_from < b.valid_to
         AND b.valid_from < a.valid_to
        """
    ).fetchall()
    bad_current = dconn.execute(
        """
        SELECT workspace_id, COUNT(*)
        FROM mart.dim_customer_scd2
        WHERE is_current = TRUE
        GROUP BY workspace_id
        HAVING COUNT(*) <> 1
        """
    ).fetchall()
    dconn.close()

    assert overlaps == [], f"Overlapping SCD2 windows on {len(overlaps)} pair(s)"
    assert bad_current == [], f"Invalid is_current flag counts on {len(bad_current)} workspace(s)"


def test_late_arriving_refunds_reconcile_to_oltp_source_ledger(sandbox_env) -> None:
    sconn = sqlite3.connect(sandbox_env["sqlite"])
    expected_refunds = sconn.execute("SELECT SUM(refund_cents) FROM refunds").fetchone()[0]
    expected_paid = sconn.execute("SELECT SUM(amount_cents) FROM invoices WHERE status = 'paid'").fetchone()[0]
    sconn.close()

    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    actual_refunds = dconn.execute("SELECT SUM(refund_cents) FROM mart.mart_bi_revenue").fetchone()[0]
    actual_net = dconn.execute("SELECT SUM(net_revenue_cents) FROM mart.mart_bi_revenue").fetchone()[0]
    dconn.close()

    assert actual_refunds == expected_refunds, (
        f"Late-arriving refund mismatch: expected {expected_refunds} cents, got {actual_refunds}"
    )
    assert actual_net == (expected_paid - expected_refunds)


def test_mrr_daily_counts_only_active_subscriptions(sandbox_env) -> None:
    sconn = sqlite3.connect(sandbox_env["sqlite"])
    expected_mrr = sconn.execute(
        "SELECT SUM(CASE WHEN status = 'active' THEN mrr_cents ELSE 0 END) FROM subscriptions"
    ).fetchone()[0]
    sconn.close()

    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    actual_mrr = dconn.execute("SELECT SUM(mrr_cents) FROM mart.fct_mrr_daily").fetchone()[0]
    dconn.close()

    assert actual_mrr == expected_mrr, f"MRR double-count or mismatch: expected {expected_mrr}, got {actual_mrr}"
