"""Meta-test proving every one of the 22 TASKFLOW_BUG_MODES breaks its targeted test."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from taskflow_data.bug_modes import ALL_BUG_MODES

SANDBOX_ROOT = Path(__file__).resolve().parents[1]

MODE_TO_TEST_NODE: dict[str, str] = {
    "fanout-join": "tests/test_sql_traps.py::test_fct_invoices_has_no_fanout_or_duplicate_grain",
    "null-not-in-trap": "tests/test_sql_traps.py::test_null_safe_anti_join_catches_not_in_trap",
    "float-rounding-drift": "tests/test_sql_traps.py::test_mart_bi_revenue_uses_exact_integer_cents",
    "duplicate-grain": "tests/test_sql_traps.py::test_fct_invoices_has_no_fanout_or_duplicate_grain",
    "truncated-load": "tests/test_etl_idempotency.py::test_extract_completeness_and_watermark_boundary",
    "non-idempotent-rerun": "tests/test_etl_idempotency.py::test_pipeline_rerun_is_idempotent",
    "tz-utc-shift": "tests/test_etl_idempotency.py::test_utc_timestamp_normalization_preserves_billing_day",
    "watermark-off-by-one": "tests/test_etl_idempotency.py::test_extract_completeness_and_watermark_boundary",
    "column-rename-drift": "tests/test_schema_contracts.py::test_billing_adjustments_csv_has_expected_schema",
    "silent-null-coercion": "tests/test_schema_contracts.py::test_staging_usage_events_have_no_silent_null_coercion",
    "orphan-fk-records": "tests/test_schema_contracts.py::test_usage_events_match_producer_contract",
    "raw-pii-in-fixtures": "tests/test_pii_hygiene.py::test_safe_dev_fixture_contains_zero_plaintext_or_weak_pii",
    "pii-in-pytest-traceback": "tests/test_pii_hygiene.py::test_pytest_failure_output_never_prints_raw_pii",
    "weak-reversible-mask": "tests/test_pii_hygiene.py::test_safe_dev_fixture_contains_zero_plaintext_or_weak_pii",
    "store-failures-pii-leak": "tests/test_pii_hygiene.py::test_duckdb_non_restricted_schemas_have_zero_pii_and_no_store_failures_leak",
    "stale-freshness-sla": "tests/test_ci_observability.py::test_usage_events_meet_freshness_sla_and_volume_baseline",
    "volume-drop-anomaly": "tests/test_ci_observability.py::test_usage_events_meet_freshness_sla_and_volume_baseline",
    "warn-hiding-error": "tests/test_ci_observability.py::test_critical_dbt_tests_never_downgraded_to_warn",
    "scd2-overlap-window": "tests/test_scd2_reconciliation.py::test_scd2_dim_has_no_overlaps_and_one_current_row_per_workspace",
    "scd2-dual-current-flag": "tests/test_scd2_reconciliation.py::test_scd2_dim_has_no_overlaps_and_one_current_row_per_workspace",
    "late-arriving-refund-drop": "tests/test_scd2_reconciliation.py::test_late_arriving_refunds_reconcile_to_oltp_source_ledger",
    "mrr-double-count": "tests/test_scd2_reconciliation.py::test_mrr_daily_counts_only_active_subscriptions",
}


def test_bug_mode_matrix_covers_all_22_modes() -> None:
    assert set(MODE_TO_TEST_NODE.keys()) == set(ALL_BUG_MODES)


@pytest.mark.parametrize("mode", ALL_BUG_MODES)
def test_bug_mode_causes_targeted_test_to_fail(mode: str) -> None:
    env = os.environ.copy()
    env["TASKFLOW_BUG_MODES"] = mode
    node = MODE_TO_TEST_NODE[mode]
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", node],
        cwd=SANDBOX_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1, (
        f"Expected {node} to fail with TASKFLOW_BUG_MODES={mode}, got exit {proc.returncode}:\n{proc.stdout}\n{proc.stderr}"
    )
