# TaskFlow Data Sandbox

Zero-Docker SQLite OLTP + DuckDB Warehouse + `dbt-duckdb` + `pytest` sandbox for the **Data Testing, Practice SQL & Automated ETL Verification** course.

## Training Setup

You can run every lab in GitHub Codespaces (in your browser) or locally on macOS, Linux, or Windows. No Docker, cloud warehouse account, or paid API key is required.

### Option A: GitHub Codespaces (zero local install)

1. Click **Use this template** -> **Create a new repository** on GitHub so you own the repo settings and Actions workflows.
2. Open your new repository, click **Code** -> **Codespaces** -> **Create codespace on main**.
3. Wait for the dev container setup to finish creating `.venv` and running `python scripts/doctor.py`.
4. Activate the environment in the terminal and run the suite:
   ```bash
   source .venv/bin/activate
   pytest -q
   ```

### Option B: Local setup (macOS, Linux, Windows)

Requires Python 3.10 or newer.

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python scripts/doctor.py
```

**Windows (PowerShell):**
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python scripts/doctor.py
```

### Run the pipeline, dbt Core tests, and pytest

```bash
PYTHONPATH=src python scripts/run_pipeline.py
(cd dbt_project && dbt build --profiles-dir .)
pytest -q
```

### Inject opt-in bug modes

Use `TASKFLOW_BUG_MODES` to verify your tests catch realistic pipeline defects:

```bash
TASKFLOW_BUG_MODES=fanout-join pytest -q tests/test_sql_traps.py
TASKFLOW_BUG_MODES=non-idempotent-rerun pytest -q tests/test_etl_idempotency.py
TASKFLOW_BUG_MODES=store-failures-pii-leak pytest -q tests/test_pii_hygiene.py
TASKFLOW_BUG_MODES=mrr-double-count pytest -q tests/test_scd2_reconciliation.py
```

Available modes (22 total):
- **Practice SQL traps:** `fanout-join`, `null-not-in-trap`, `float-rounding-drift`, `duplicate-grain`
- **ETL/ELT & idempotency:** `truncated-load`, `non-idempotent-rerun`, `tz-utc-shift`, `watermark-off-by-one`
- **Schema contracts & drift:** `column-rename-drift`, `silent-null-coercion`, `orphan-fk-records`
- **PII & privacy hygiene:** `raw-pii-in-fixtures`, `pii-in-pytest-traceback`, `weak-reversible-mask`, `store-failures-pii-leak`
- **CI gates & observability:** `stale-freshness-sla`, `volume-drop-anomaly`, `warn-hiding-error`
- **SCD2 & BI reconciliation:** `scd2-overlap-window`, `scd2-dual-current-flag`, `late-arriving-refund-drop`, `mrr-double-count`

## Repository layout

- `src/taskflow_data/`: Deterministic SQLite seeder (`seed_oltp.py`), salted HMAC masker (`masking.py`), DuckDB ETL (`etl.py`), contract validator (`contracts.py`), PII scanner (`pii_scanner.py`), and bug injector (`bug_modes.py`).
- `contracts/`: Producer-consumer YAML contracts (`usage_events.yml`, `invoices.yml`).
- `dbt_project/`: `dbt-duckdb` staging and mart models, `schema.yml` generic tests, and singular SQL assertions.
- `tests/`: Parameterized `pytest` suites plus `test_bug_modes_matrix.py` verifying all 22 modes.
- `.github/workflows/`: CI data quality gate and weekly canary verification workflows.
