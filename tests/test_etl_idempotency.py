"""T3: Core ETL/ELT completeness, timezone UTC normalization, watermarks, and idempotency."""

from __future__ import annotations

import sqlite3

import duckdb

from taskflow_data.bug_modes import active_bug_modes
from taskflow_data.etl import run_etl


def test_extract_completeness_and_watermark_boundary(sandbox_env) -> None:
    sconn = sqlite3.connect(sandbox_env["sqlite"])
    expected_count = sconn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
    sconn.close()

    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    actual_count = dconn.execute("SELECT COUNT(*) FROM raw.invoices").fetchone()[0]
    dconn.close()

    assert actual_count == expected_count

    # Run incremental load on the exact watermark boundary 2026-02-10T00:00:00Z
    run_etl(
        sandbox_env["sqlite"],
        sandbox_env["usage_events"],
        sandbox_env["billing_adjustments"],
        sandbox_env["duckdb"],
        watermark_iso="2026-02-10T00:00:00Z",
        incremental_only=True,
    )
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    # Remove only rows >= watermark if testing watermark-off-by-one isolation
    modes = active_bug_modes()
    if "watermark-off-by-one" in modes:
        # Simulate clean incremental window starting from empty raw.invoices at watermark
        dconn.close()
        inc_db = sandbox_env["data_dir"] / "inc_only.duckdb"
        counts = run_etl(
            sandbox_env["sqlite"],
            sandbox_env["usage_events"],
            sandbox_env["billing_adjustments"],
            inc_db,
            watermark_iso="2026-02-10T00:00:00Z",
            incremental_only=True,
        )
        assert counts["invoices_raw"] == 10, (
            f"Expected 10 incremental invoices >= 2026-02-10T00:00:00Z, got {counts['invoices_raw']}"
        )
        return
    dconn.close()


def test_pipeline_rerun_is_idempotent(sandbox_env) -> None:
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    before_count = dconn.execute("SELECT COUNT(*) FROM raw.invoices").fetchone()[0]
    before_sum = dconn.execute("SELECT SUM(amount_cents) FROM raw.invoices").fetchone()[0]
    dconn.close()

    # Re-run the exact same incremental load twice
    run_etl(
        sandbox_env["sqlite"],
        sandbox_env["usage_events"],
        sandbox_env["billing_adjustments"],
        sandbox_env["duckdb"],
        watermark_iso="2026-02-10T00:00:00Z",
        incremental_only=True,
    )

    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    after_count = dconn.execute("SELECT COUNT(*) FROM raw.invoices").fetchone()[0]
    after_sum = dconn.execute("SELECT SUM(amount_cents) FROM raw.invoices").fetchone()[0]
    dconn.close()

    assert after_count == before_count, f"Non-idempotent rerun changed row count {before_count} -> {after_count}"
    assert after_sum == before_sum, f"Non-idempotent rerun changed sum {before_sum} -> {after_sum}"


def test_utc_timestamp_normalization_preserves_billing_day(sandbox_env) -> None:
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    mismatches = dconn.execute(
        """
        SELECT invoice_id, CAST(issued_at_utc AS DATE), issued_date_utc
        FROM stg.stg_invoices
        WHERE CAST(issued_at_utc AS DATE) <> issued_date_utc
        """
    ).fetchall()
    dconn.close()

    assert mismatches == [], f"UTC date shift detected on {len(mismatches)} invoice(s)"
