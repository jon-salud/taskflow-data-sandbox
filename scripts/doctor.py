#!/usr/bin/env python3
"""Preflight environment verification for TaskFlow Data Sandbox."""

from __future__ import annotations

import importlib
import shutil
import sqlite3
import sys


def main() -> int:
    ok = True
    print(f"Python: {sys.version.split()[0]}")
    if sys.version_info < (3, 10):
        print("  [FAIL] Python 3.10 or newer is required.")
        ok = False
    else:
        print("  [OK] Python >= 3.10")

    required_modules = [
        ("sqlite3", "stdlib sqlite3"),
        ("duckdb", "DuckDB Python package"),
        ("dbt.version", "dbt-core"),
        ("dbt.adapters.duckdb", "dbt-duckdb adapter"),
        ("pytest", "pytest runner"),
        ("faker", "Faker synthetic generator"),
        ("yaml", "PyYAML contract parser"),
    ]
    for mod_name, label in required_modules:
        try:
            mod = importlib.import_module(mod_name)
            ver = getattr(mod, "__version__", "installed")
            print(f"  [OK] {label}: {ver}")
        except Exception as exc:
            print(f"  [FAIL] {label}: {exc}")
            ok = False

    # Smoke query across SQLite + DuckDB
    try:
        sconn = sqlite3.connect(":memory:")
        sval = sconn.execute("SELECT 42").fetchone()[0]
        sconn.close()
        import duckdb

        dconn = duckdb.connect(":memory:")
        dval = dconn.execute("SELECT DATE_TRUNC('month', DATE '2026-02-14')::VARCHAR").fetchone()[0]
        dconn.close()
        print(f"  [OK] In-memory SQLite ({sval}) + DuckDB ({dval}) smoke check")
    except Exception as exc:
        print(f"  [FAIL] Smoke check failed: {exc}")
        ok = False

    # Optional CLI tools
    for tool in ("dbt", "duckdb", "sqlite3", "git"):
        found = shutil.which(tool)
        tag = "OK" if found else "WARN (optional)"
        print(f"  [{tag}] CLI `{tool}`: {found or 'not on PATH (Python APIs still work)'}")

    if not ok:
        print("\nPreflight failed. Install dependencies with: pip install -r requirements.txt")
        return 1

    print("\nPreflight passed. You are ready to run pytest and dbt tests.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
