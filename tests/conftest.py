"""Shared isolated DuckDB + SQLite fixtures for TaskFlow Data Sandbox tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from taskflow_data.bug_modes import active_bug_modes
from taskflow_data.etl import run_etl
from taskflow_data.seed_oltp import seed_oltp


@pytest.fixture()
def sandbox_env(tmp_path: Path) -> dict[str, Path]:
    """Seed OLTP + raw drops and run ETL into an isolated tmp_path DuckDB warehouse."""
    modes = active_bug_modes()
    data_dir = tmp_path / "data"
    paths = seed_oltp(data_dir, seed=42, bug_modes=modes)
    duckdb_path = data_dir / "taskflow_warehouse.duckdb"
    run_etl(
        paths["sqlite"],
        paths["usage_events"],
        paths["billing_adjustments"],
        duckdb_path,
        bug_modes=modes,
    )
    return {
        **paths,
        "data_dir": data_dir,
        "duckdb": duckdb_path,
        "safe_csv": data_dir / "safe_dev_users.csv",
    }
