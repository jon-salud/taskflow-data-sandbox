"""T4: Schema validation, data contracts, and upstream drift detection."""

from __future__ import annotations

from pathlib import Path

import duckdb

from taskflow_data.contracts import validate_csv_columns, validate_jsonl_contract

CONTRACTS_DIR = Path(__file__).resolve().parents[1] / "contracts"


def test_usage_events_match_producer_contract(sandbox_env) -> None:
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    valid_workspaces = {
        r[0] for r in dconn.execute("SELECT workspace_id FROM raw.workspaces").fetchall()
    }
    dconn.close()

    violations = validate_jsonl_contract(
        sandbox_env["usage_events"],
        CONTRACTS_DIR / "usage_events.yml",
        fk_sets={"workspaces.workspace_id": valid_workspaces},
    )
    assert violations == [], f"Contract violations in usage_events.jsonl: {violations}"


def test_billing_adjustments_csv_has_expected_schema(sandbox_env) -> None:
    missing = validate_csv_columns(
        sandbox_env["billing_adjustments"],
        ("adjustment_id", "invoice_id", "workspace_id", "amount_cents", "currency", "recorded_at"),
    )
    assert missing == [], f"Upstream column drift detected, missing: {missing}"


def test_staging_usage_events_have_no_silent_null_coercion(sandbox_env) -> None:
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    null_ts_count = dconn.execute(
        "SELECT COUNT(*) FROM stg.stg_usage_events WHERE event_ts_utc IS NULL"
    ).fetchone()[0]
    dconn.close()

    assert null_ts_count == 0, f"Silent NULL timestamp coercion on {null_ts_count} row(s)"
