"""Incremental SQLite OLTP + CSV/JSONL -> DuckDB Warehouse ETL pipeline."""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import duckdb

from .bug_modes import active_bug_modes
from .masking import export_safe_dev_users


def _parse_iso_utc(raw: str | None) -> str | None:
    if raw is None or raw == "":
        return None
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def run_etl(
    sqlite_path: Path,
    usage_events_path: Path,
    billing_adjustments_path: Path,
    duckdb_path: Path,
    *,
    watermark_iso: str = "2026-02-10T00:00:00Z",
    incremental_only: bool = False,
    bug_modes: Iterable[str] | None = None,
) -> dict[str, int]:
    """Extract OLTP + raw drops into DuckDB star schema with opt-in defect modes."""
    modes = active_bug_modes(bug_modes)
    sqlite_path = Path(sqlite_path)
    duckdb_path = Path(duckdb_path)
    duckdb_path.parent.mkdir(parents=True, exist_ok=True)

    safe_csv = duckdb_path.parent / "safe_dev_users.csv"
    export_safe_dev_users(sqlite_path, safe_csv, bug_modes=modes)

    sconn = sqlite3.connect(sqlite_path)
    sconn.row_factory = sqlite3.Row

    dconn = duckdb.connect(str(duckdb_path))
    dconn.execute("CREATE SCHEMA IF NOT EXISTS raw;")
    dconn.execute("CREATE SCHEMA IF NOT EXISTS stg;")
    dconn.execute("CREATE SCHEMA IF NOT EXISTS mart;")
    dconn.execute("CREATE SCHEMA IF NOT EXISTS restricted_pii;")

    # Keep restricted PII isolated in restricted_pii schema unless leaked intentionally
    pii_rows = sconn.execute("SELECT user_id, full_name, email, phone, tax_id, signup_ip, created_at FROM restricted_pii_users").fetchall()
    dconn.execute(
        """
        CREATE OR REPLACE TABLE restricted_pii.users (
            user_id INTEGER,
            full_name VARCHAR,
            email VARCHAR,
            phone VARCHAR,
            tax_id VARCHAR,
            signup_ip VARCHAR,
            created_at TIMESTAMP
        );
        """
    )
    dconn.executemany(
        "INSERT INTO restricted_pii.users VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(r["user_id"], r["full_name"], r["email"], r["phone"], r["tax_id"], r["signup_ip"], _parse_iso_utc(r["created_at"])) for r in pii_rows],
    )

    # Safe dev masked users in raw.safe_users
    dconn.execute(
        f"""
        CREATE OR REPLACE TABLE raw.safe_users AS
        SELECT * FROM read_csv_auto('{safe_csv.as_posix()}', header=true);
        """
    )

    # Extract workspaces, seats, subscriptions, history
    for tbl, query in (
        ("workspaces", "SELECT workspace_id, owner_user_id, workspace_name, tier, country_code, created_at FROM workspaces"),
        ("workspace_seats", "SELECT seat_id, workspace_id, user_id, role, assigned_at FROM workspace_seats"),
        ("subscriptions", "SELECT subscription_id, workspace_id, plan_name, mrr_cents, status, started_at, canceled_at, updated_at FROM subscriptions"),
        ("customer_tier_history", "SELECT history_id, workspace_id, plan_name, account_segment, effective_from, effective_to FROM customer_tier_history"),
    ):
        rows = [tuple(r) for r in sconn.execute(query).fetchall()]
        dconn.execute(f"DROP TABLE IF EXISTS raw.{tbl};")
        if tbl == "workspaces":
            dconn.execute("CREATE TABLE raw.workspaces (workspace_id INTEGER, owner_user_id INTEGER, workspace_name VARCHAR, tier VARCHAR, country_code VARCHAR, created_at VARCHAR);")
        elif tbl == "workspace_seats":
            dconn.execute("CREATE TABLE raw.workspace_seats (seat_id INTEGER, workspace_id INTEGER, user_id INTEGER, role VARCHAR, assigned_at VARCHAR);")
        elif tbl == "subscriptions":
            dconn.execute("CREATE TABLE raw.subscriptions (subscription_id INTEGER, workspace_id INTEGER, plan_name VARCHAR, mrr_cents INTEGER, status VARCHAR, started_at VARCHAR, canceled_at VARCHAR, updated_at VARCHAR);")
        else:
            dconn.execute("CREATE TABLE raw.customer_tier_history (history_id INTEGER, workspace_id INTEGER, plan_name VARCHAR, account_segment VARCHAR, effective_from VARCHAR, effective_to VARCHAR);")
        if rows:
            placeholders = ", ".join(["?"] * len(rows[0]))
            dconn.executemany(f"INSERT INTO raw.{tbl} VALUES ({placeholders})", rows)

    # Invoices with watermark + truncation + non-idempotent rerun + tz shift bugs
    dconn.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.invoices (
            invoice_id INTEGER,
            workspace_id INTEGER,
            subscription_id INTEGER,
            billing_period VARCHAR,
            issued_at VARCHAR,
            amount_cents INTEGER,
            currency VARCHAR,
            status VARCHAR,
            updated_at VARCHAR
        );
        """
    )
    if incremental_only:
        op = ">" if "watermark-off-by-one" in modes else ">="
        inv_rows = [
            tuple(r)
            for r in sconn.execute(
                f"SELECT invoice_id, workspace_id, subscription_id, billing_period, issued_at, amount_cents, currency, status, updated_at FROM invoices WHERE updated_at {op} ? ORDER BY invoice_id",
                (watermark_iso,),
            ).fetchall()
        ]
    else:
        inv_rows = [
            tuple(r)
            for r in sconn.execute(
                "SELECT invoice_id, workspace_id, subscription_id, billing_period, issued_at, amount_cents, currency, status, updated_at FROM invoices ORDER BY invoice_id"
            ).fetchall()
        ]

    if "truncated-load" in modes and len(inv_rows) > 3:
        inv_rows = inv_rows[:-3]

    if "non-idempotent-rerun" not in modes:
        if incremental_only and inv_rows:
            ids = [r[0] for r in inv_rows]
            placeholders = ", ".join(["?"] * len(ids))
            dconn.execute(f"DELETE FROM raw.invoices WHERE invoice_id IN ({placeholders})", ids)
        elif not incremental_only:
            dconn.execute("DELETE FROM raw.invoices;")

    if inv_rows:
        dconn.executemany("INSERT INTO raw.invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", inv_rows)

    # Refunds (late-arriving-refund-drop skips refunds whose recorded_at > watermark when refunded_at <= watermark)
    dconn.execute("DROP TABLE IF EXISTS raw.refunds;")
    dconn.execute(
        "CREATE TABLE raw.refunds (refund_id INTEGER, invoice_id INTEGER, workspace_id INTEGER, refund_cents INTEGER, refunded_at VARCHAR, recorded_at VARCHAR, reason VARCHAR);"
    )
    if "late-arriving-refund-drop" in modes:
        ref_rows = [
            tuple(r)
            for r in sconn.execute(
                "SELECT refund_id, invoice_id, workspace_id, refund_cents, refunded_at, recorded_at, reason FROM refunds WHERE refunded_at <= ?",
                (watermark_iso,),
            ).fetchall()
        ]
        # Buggy watermark filter uses event date <= watermark on an already-closed Jan batch, dropping Feb-recorded late adjustments!
        ref_rows = [r for r in ref_rows if r[5] <= watermark_iso]
    else:
        ref_rows = [
            tuple(r)
            for r in sconn.execute(
                "SELECT refund_id, invoice_id, workspace_id, refund_cents, refunded_at, recorded_at, reason FROM refunds ORDER BY refund_id"
            ).fetchall()
        ]
    if ref_rows:
        dconn.executemany("INSERT INTO raw.refunds VALUES (?, ?, ?, ?, ?, ?, ?)", ref_rows)

    # Usage events JSONL
    usage_records = [json.loads(line) for line in Path(usage_events_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    dconn.execute("DROP TABLE IF EXISTS raw.usage_events;")
    dconn.execute("CREATE TABLE raw.usage_events (event_id VARCHAR, workspace_id INTEGER, event_type VARCHAR, event_ts VARCHAR, units INTEGER);")
    if usage_records:
        dconn.executemany(
            "INSERT INTO raw.usage_events VALUES (?, ?, ?, ?, ?)",
            [(r["event_id"], r["workspace_id"], r["event_type"], r["event_ts"], r["units"]) for r in usage_records],
        )

    # Billing adjustments CSV
    with Path(billing_adjustments_path).open("r", encoding="utf-8", newline="") as fh:
        adj_rows = list(csv.DictReader(fh))
    dconn.execute("DROP TABLE IF EXISTS raw.billing_adjustments;")
    if adj_rows and "invoice_total_cents" in adj_rows[0]:
        dconn.execute("CREATE TABLE raw.billing_adjustments (adjustment_id VARCHAR, invoice_id INTEGER, workspace_id INTEGER, invoice_total_cents INTEGER, currency VARCHAR, recorded_at VARCHAR);")
        dconn.executemany(
            "INSERT INTO raw.billing_adjustments VALUES (?, ?, ?, ?, ?, ?)",
            [(r["adjustment_id"], int(r["invoice_id"]), int(r["workspace_id"]), int(r["invoice_total_cents"]), r["currency"], r["recorded_at"]) for r in adj_rows],
        )
    else:
        dconn.execute("CREATE TABLE raw.billing_adjustments (adjustment_id VARCHAR, invoice_id INTEGER, workspace_id INTEGER, amount_cents INTEGER, currency VARCHAR, recorded_at VARCHAR);")
        dconn.executemany(
            "INSERT INTO raw.billing_adjustments VALUES (?, ?, ?, ?, ?, ?)",
            [(r["adjustment_id"], int(r["invoice_id"]), int(r["workspace_id"]), int(r["amount_cents"]), r["currency"], r["recorded_at"]) for r in adj_rows],
        )

    # Staging models
    tz_expr = (
        "CAST(STRPTIME(SUBSTR(issued_at, 1, 19), '%Y-%m-%dT%H:%M:%S') - INTERVAL '5 hours' AS DATE)"
        if "tz-utc-shift" in modes
        else "CAST(STRPTIME(SUBSTR(issued_at, 1, 19), '%Y-%m-%dT%H:%M:%S') AS DATE)"
    )
    dconn.execute(
        f"""
        CREATE OR REPLACE TABLE stg.stg_invoices AS
        SELECT
            invoice_id,
            workspace_id,
            subscription_id,
            CAST(billing_period AS DATE) AS billing_period,
            STRPTIME(SUBSTR(issued_at, 1, 19), '%Y-%m-%dT%H:%M:%S') AS issued_at_utc,
            {tz_expr} AS issued_date_utc,
            amount_cents,
            currency,
            status,
            STRPTIME(SUBSTR(updated_at, 1, 19), '%Y-%m-%dT%H:%M:%S') AS updated_at_utc
        FROM raw.invoices;
        """
    )

    dconn.execute(
        """
        CREATE OR REPLACE TABLE stg.stg_usage_events AS
        SELECT
            event_id,
            workspace_id,
            event_type,
            TRY_STRPTIME(SUBSTR(event_ts, 1, 19), '%Y-%m-%dT%H:%M:%S') AS event_ts_utc,
            units
        FROM raw.usage_events;
        """
    )

    # SCD2 dim_customer_scd2
    if "scd2-overlap-window" in modes:
        valid_to_expr = "COALESCE(STRPTIME(SUBSTR(effective_to, 1, 19), '%Y-%m-%dT%H:%M:%S') + INTERVAL '2 days', TIMESTAMP '9999-12-31 00:00:00')"
    else:
        valid_to_expr = "COALESCE(STRPTIME(SUBSTR(effective_to, 1, 19), '%Y-%m-%dT%H:%M:%S'), TIMESTAMP '9999-12-31 00:00:00')"

    is_current_expr = "TRUE" if "scd2-dual-current-flag" in modes else "(effective_to IS NULL)"
    dconn.execute(
        f"""
        CREATE OR REPLACE TABLE mart.dim_customer_scd2 AS
        SELECT
            history_id AS scd_key,
            workspace_id,
            plan_name,
            account_segment,
            STRPTIME(SUBSTR(effective_from, 1, 19), '%Y-%m-%dT%H:%M:%S') AS valid_from,
            {valid_to_expr} AS valid_to,
            {is_current_expr} AS is_current
        FROM raw.customer_tier_history;
        """
    )

    # fct_invoices (with optional fanout-join or duplicate-grain or float-rounding-drift)
    if "fanout-join" in modes:
        dconn.execute(
            """
            CREATE OR REPLACE TABLE mart.fct_invoices AS
            SELECT
                i.invoice_id,
                i.workspace_id,
                i.subscription_id,
                i.billing_period,
                i.issued_date_utc,
                i.amount_cents,
                i.currency,
                i.status
            FROM stg.stg_invoices i
            JOIN raw.workspace_seats ws ON ws.workspace_id = i.workspace_id;
            """
        )
    elif "duplicate-grain" in modes:
        dconn.execute(
            """
            CREATE OR REPLACE TABLE mart.fct_invoices AS
            SELECT invoice_id, workspace_id, subscription_id, billing_period, issued_date_utc, amount_cents, currency, status FROM stg.stg_invoices
            UNION ALL
            SELECT invoice_id, workspace_id, subscription_id, billing_period, issued_date_utc, amount_cents, currency, status FROM stg.stg_invoices WHERE invoice_id <= 2;
            """
        )
    else:
        dconn.execute(
            """
            CREATE OR REPLACE TABLE mart.fct_invoices AS
            SELECT
                invoice_id,
                workspace_id,
                subscription_id,
                billing_period,
                issued_date_utc,
                amount_cents,
                currency,
                status
            FROM stg.stg_invoices;
            """
        )

    # fct_mrr_daily
    if "mrr-double-count" in modes:
        dconn.execute(
            """
            CREATE OR REPLACE TABLE mart.fct_mrr_daily AS
            SELECT
                workspace_id,
                SUM(mrr_cents) AS mrr_cents
            FROM raw.subscriptions
            GROUP BY workspace_id;
            """
        )
    else:
        dconn.execute(
            """
            CREATE OR REPLACE TABLE mart.fct_mrr_daily AS
            SELECT
                workspace_id,
                SUM(CASE WHEN status = 'active' THEN mrr_cents ELSE 0 END) AS mrr_cents
            FROM raw.subscriptions
            GROUP BY workspace_id;
            """
        )

    # mart_bi_revenue (exact integer cents vs float rounding drift)
    if "float-rounding-drift" in modes:
        dconn.execute(
            """
            CREATE OR REPLACE TABLE mart.mart_bi_revenue AS
            SELECT
                f.billing_period,
                CAST(ROUND(SUM(CAST(f.amount_cents AS DOUBLE) / 100.0 * 0.999) * 100) AS BIGINT) AS gross_revenue_cents,
                COALESCE((SELECT SUM(r.refund_cents) FROM raw.refunds r WHERE DATE_TRUNC('month', STRPTIME(SUBSTR(r.refunded_at, 1, 19), '%Y-%m-%dT%H:%M:%S')) = f.billing_period), 0) AS refund_cents
            FROM mart.fct_invoices f
            WHERE f.status = 'paid'
            GROUP BY f.billing_period;
            """
        )
    else:
        dconn.execute(
            """
            CREATE OR REPLACE TABLE mart.mart_bi_revenue AS
            WITH paid AS (
                SELECT billing_period, SUM(amount_cents) AS gross_revenue_cents
                FROM mart.fct_invoices
                WHERE status = 'paid'
                GROUP BY billing_period
            ),
            ref AS (
                SELECT
                    CAST(DATE_TRUNC('month', STRPTIME(SUBSTR(refunded_at, 1, 19), '%Y-%m-%dT%H:%M:%S')) AS DATE) AS billing_period,
                    SUM(refund_cents) AS refund_cents
                FROM raw.refunds
                GROUP BY 1
            )
            SELECT
                p.billing_period,
                p.gross_revenue_cents,
                COALESCE(r.refund_cents, 0) AS refund_cents,
                p.gross_revenue_cents - COALESCE(r.refund_cents, 0) AS net_revenue_cents
            FROM paid p
            LEFT JOIN ref r ON r.billing_period = p.billing_period
            ORDER BY p.billing_period;
            """
        )

    counts = {
        "invoices_raw": dconn.execute("SELECT COUNT(*) FROM raw.invoices").fetchone()[0],
        "fct_invoices": dconn.execute("SELECT COUNT(*) FROM mart.fct_invoices").fetchone()[0],
        "dim_customer_scd2": dconn.execute("SELECT COUNT(*) FROM mart.dim_customer_scd2").fetchone()[0],
        "refunds_raw": dconn.execute("SELECT COUNT(*) FROM raw.refunds").fetchone()[0],
        "usage_events_raw": dconn.execute("SELECT COUNT(*) FROM raw.usage_events").fetchone()[0],
    }

    sconn.close()
    dconn.close()
    return counts
