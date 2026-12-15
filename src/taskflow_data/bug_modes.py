"""Opt-in bug mode parsing and validation for TaskFlow Data Sandbox."""

from __future__ import annotations

import os
from typing import Iterable

ALL_BUG_MODES: tuple[str, ...] = (
    # T2: Practice SQL traps
    "fanout-join",
    "null-not-in-trap",
    "float-rounding-drift",
    "duplicate-grain",
    # T3: Core ETL/ELT & idempotency
    "truncated-load",
    "non-idempotent-rerun",
    "tz-utc-shift",
    "watermark-off-by-one",
    # T4: Schema validation & data contracts
    "column-rename-drift",
    "silent-null-coercion",
    "orphan-fk-records",
    # T5 (R3): PII masking & privacy hygiene
    "raw-pii-in-fixtures",
    "pii-in-pytest-traceback",
    "weak-reversible-mask",
    "store-failures-pii-leak",
    # T6 / T8: dbt + pytest CI & observability gates
    "stale-freshness-sla",
    "volume-drop-anomaly",
    "warn-hiding-error",
    # T7 (R3): SCD Type 2, late-arriving data & BI reconciliation
    "scd2-overlap-window",
    "scd2-dual-current-flag",
    "late-arriving-refund-drop",
    "mrr-double-count",
)

BUG_MODE_SET = frozenset(ALL_BUG_MODES)


def parse_bug_modes(raw: str | Iterable[str] | None = None) -> set[str]:
    """Parse and validate bug modes from a comma-separated string or iterable."""
    if raw is None:
        raw = os.environ.get("TASKFLOW_BUG_MODES", "")
    if isinstance(raw, str):
        tokens = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        tokens = [str(part).strip() for part in raw if str(part).strip()]

    unknown = sorted(set(tokens) - BUG_MODE_SET)
    if unknown:
        raise ValueError(
            f"Unknown TASKFLOW_BUG_MODES value(s): {', '.join(unknown)}. "
            f"Valid modes: {', '.join(ALL_BUG_MODES)}"
        )
    return set(tokens)


def active_bug_modes(explicit: Iterable[str] | None = None) -> set[str]:
    """Return active bug modes from explicit argument or TASKFLOW_BUG_MODES env var."""
    if explicit is not None:
        return parse_bug_modes(explicit)
    return parse_bug_modes(os.environ.get("TASKFLOW_BUG_MODES", ""))
