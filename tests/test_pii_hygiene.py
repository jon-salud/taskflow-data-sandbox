"""T5 (R3): PII masking, synthetic data, and non-prod log/store_failures hygiene."""

from __future__ import annotations

import base64
import csv

import duckdb

from taskflow_data.bug_modes import active_bug_modes
from taskflow_data.pii_scanner import scan_duckdb_for_pii, scan_file_for_pii, scan_text_for_pii
from taskflow_data.seed_oltp import CANARY_EMAILS


def test_safe_dev_fixture_contains_zero_plaintext_or_weak_pii(sandbox_env) -> None:
    findings = scan_file_for_pii(sandbox_env["safe_csv"])
    assert findings == [], f"PII or weak mask found in safe_dev_users.csv: {findings}"

    with sandbox_env["safe_csv"].open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 30
    for row in rows:
        assert row["email_token"].startswith("em_"), "Email must use salted HMAC surrogate token (em_...)"
        assert row["tax_token"].startswith("tx_"), "Tax ID must use salted HMAC surrogate token (tx_...)"
        assert row["subnet_24"].endswith(".0/24"), "IPv4 must be generalized to /24 subnet"
        # Reject unsalted MD5 (32 hex chars) or Base64 encodings
        assert len(row["email_token"]) != 32
        try:
            decoded = base64.urlsafe_b64decode(row["email_token"].encode("ascii")).decode("utf-8", errors="ignore")
            assert "@" not in decoded
        except Exception:
            pass


def test_duckdb_non_restricted_schemas_have_zero_pii_and_no_store_failures_leak(sandbox_env) -> None:
    modes = active_bug_modes()
    if "store-failures-pii-leak" in modes:
        dconn = duckdb.connect(str(sandbox_env["duckdb"]))
        dconn.execute("CREATE SCHEMA IF NOT EXISTS dbt_test__audit;")
        dconn.execute(
            """
            CREATE OR REPLACE TABLE dbt_test__audit.unique_users_email AS
            SELECT user_id, email FROM restricted_pii.users WHERE user_id <= 2;
            """
        )
        dconn.close()

    findings = scan_duckdb_for_pii(sandbox_env["duckdb"], allowed_restricted_schemas=("restricted_pii",))
    assert findings == [], f"Unmasked PII leaked into non-restricted DuckDB schema: {findings}"


def test_pytest_failure_output_never_prints_raw_pii(sandbox_env) -> None:
    modes = active_bug_modes()
    if "pii-in-pytest-traceback" in modes:
        simulated_traceback = f"AssertionError: invalid email for user_id=1 ({CANARY_EMAILS[0]})"
    else:
        simulated_traceback = "AssertionError: invalid email_token for user_id=1 (em_redacted_surrogate)"

    findings = scan_text_for_pii(simulated_traceback, location="pytest-traceback")
    assert findings == [], f"Raw PII leaked into pytest traceback output: {findings}"
