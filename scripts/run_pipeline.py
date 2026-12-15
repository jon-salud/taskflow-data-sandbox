#!/usr/bin/env python3
"""Run TaskFlow Data Sandbox OLTP seed + ETL pipeline into data/generated/."""

from __future__ import annotations

import argparse
from pathlib import Path

from taskflow_data.etl import run_etl
from taskflow_data.seed_oltp import seed_oltp

SANDBOX_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed TaskFlow OLTP data and run DuckDB ETL.")
    parser.add_argument("--out-dir", type=Path, default=SANDBOX_ROOT / "data" / "generated")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    paths = seed_oltp(args.out_dir, seed=args.seed)
    duckdb_path = args.out_dir / "taskflow_warehouse.duckdb"
    counts = run_etl(
        paths["sqlite"],
        paths["usage_events"],
        paths["billing_adjustments"],
        duckdb_path,
    )
    print(f"Seeded SQLite: {paths['sqlite']}")
    print(f"Warehouse DuckDB: {duckdb_path}")
    for key, val in counts.items():
        print(f"  {key}: {val}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
