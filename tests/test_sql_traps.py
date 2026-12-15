"""T2: Practice SQL testing for fan-out joins, NULL traps, float drift, and duplicate grain."""

from __future__ import annotations

import sqlite3

import duckdb

from taskflow_data.bug_modes import active_bug_modes


def test_fct_invoices_has_no_fanout_or_duplicate_grain(sandbox_env) -> None:
    sconn = sqlite3.connect(sandbox_env["sqlite"])
    expected_rows = sconn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
    expected_sum = sconn.execute("SELECT SUM(amount_cents) FROM invoices").fetchone()[0]
    sconn.close()

    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    actual_rows = dconn.execute("SELECT COUNT(*) FROM mart.fct_invoices").fetchone()[0]
    actual_sum = dconn.execute("SELECT SUM(amount_cents) FROM mart.fct_invoices").fetchone()[0]
    dups = dconn.execute(
        "SELECT invoice_id, COUNT(*) FROM mart.fct_invoices GROUP BY invoice_id HAVING COUNT(*) > 1"
    ).fetchall()
    dconn.close()

    assert dups == [], f"Duplicate invoice_id grain detected: {len(dups)} key(s)"
    assert actual_rows == expected_rows, f"Row count mismatch: expected {expected_rows}, got {actual_rows}"
    assert actual_sum == expected_sum, f"Exact integer cent sum mismatch: expected {expected_sum}, got {actual_sum}"


def test_null_safe_anti_join_catches_not_in_trap(sandbox_env) -> None:
    """Workspaces without a canceled subscription must use NOT EXISTS rather than NOT IN (NULL)."""
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    modes = active_bug_modes()

    # Safe pattern: NOT EXISTS / IS NOT NULL filter
    safe_ids = [
        r[0]
        for r in dconn.execute(
            """
            SELECT w.workspace_id
            FROM raw.workspaces w
            WHERE NOT EXISTS (
                SELECT 1 FROM raw.subscriptions s
                WHERE s.workspace_id = w.workspace_id AND s.canceled_at IS NOT NULL
            )
            ORDER BY w.workspace_id
            """
        ).fetchall()
    ]

    if "null-not-in-trap" in modes:
        # Deliberate buggy query taught in T2: NOT IN over nullable canceled_at column
        actual_ids = [
            r[0]
            for r in dconn.execute(
                """
                SELECT w.workspace_id
                FROM raw.workspaces w
                WHERE w.workspace_id NOT IN (
                    SELECT CASE WHEN s.canceled_at IS NOT NULL THEN s.workspace_id ELSE NULL END
                    FROM raw.subscriptions s
                )
                ORDER BY w.workspace_id
                """
            ).fetchall()
        ]
    else:
        actual_ids = safe_ids
    dconn.close()

    assert actual_ids == safe_ids
    assert len(actual_ids) == 9


def test_mart_bi_revenue_uses_exact_integer_cents(sandbox_env) -> None:
    sconn = sqlite3.connect(sandbox_env["sqlite"])
    expected_paid_cents = sconn.execute(
        "SELECT billing_period, SUM(amount_cents) FROM invoices WHERE status = 'paid' GROUP BY billing_period ORDER BY billing_period"
    ).fetchall()
    sconn.close()

    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    actual_paid_cents = dconn.execute(
        "SELECT CAST(billing_period AS VARCHAR), gross_revenue_cents FROM mart.mart_bi_revenue ORDER BY billing_period"
    ).fetchall()
    dconn.close()

    assert actual_paid_cents == expected_paid_cents
