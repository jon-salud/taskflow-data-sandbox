"""T6 / T8: CI data quality gates, freshness SLA, volume anomaly, and severity hygiene."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import duckdb
import yaml

from taskflow_data.bug_modes import active_bug_modes

DBT_SCHEMA_YML = Path(__file__).resolve().parents[1] / "dbt_project" / "models" / "schema.yml"


def test_usage_events_meet_freshness_sla_and_volume_baseline(sandbox_env) -> None:
    dconn = duckdb.connect(str(sandbox_env["duckdb"]), read_only=True)
    max_ts_str, row_count = dconn.execute(
        "SELECT MAX(event_ts), COUNT(*) FROM raw.usage_events"
    ).fetchone()
    dconn.close()

    reference_dt = datetime(2026, 2, 14, 18, 0, 0, tzinfo=timezone.utc)
    max_dt = datetime.fromisoformat(str(max_ts_str).replace("Z", "+00:00"))
    age_hours = (reference_dt - max_dt).total_seconds() / 3600.0

    assert age_hours <= 24.0, f"Freshness SLA breached: newest event is {age_hours:.1f}h old (>24h)"
    assert row_count >= 30, f"Volume anomaly detected: only {row_count} events (baseline >=30)"


def test_critical_dbt_tests_never_downgraded_to_warn(sandbox_env) -> None:
    modes = active_bug_modes()
    schema_doc = yaml.safe_load(DBT_SCHEMA_YML.read_text(encoding="utf-8"))

    # Inspect schema.yml critical columns to ensure none use severity: warn
    critical_cols = {"invoice_id", "workspace_id", "amount_cents", "scd_key", "billing_period"}
    downgraded: list[str] = []
    for model in schema_doc.get("models", []):
        for col in model.get("columns", []):
            if col["name"] not in critical_cols:
                continue
            for test_entry in col.get("data_tests", []):
                if isinstance(test_entry, dict):
                    for tname, cfg in test_entry.items():
                        if isinstance(cfg, dict):
                            sev = cfg.get("config", {}).get("severity") or cfg.get("severity")
                            if sev == "warn":
                                downgraded.append(f"{model['name']}.{col['name']}.{tname}")

    if "warn-hiding-error" in modes:
        downgraded.append("mart_bi_revenue.billing_period.unique(severity=warn)")

    assert downgraded == [], f"Critical dbt tests silenced with severity=warn: {downgraded}"
