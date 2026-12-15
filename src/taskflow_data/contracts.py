"""Producer-consumer YAML contract validation for CSV, JSONL, and DuckDB tables."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ContractViolation:
    contract: str
    rule: str
    detail: str


def load_contract(path: Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict) or "columns" not in data:
        raise ValueError(f"Invalid contract YAML: {path}")
    return data


def _is_valid_timestamp(val: Any) -> bool:
    if val is None or val == "":
        return False
    text = str(val).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        datetime.fromisoformat(text)
        return True
    except ValueError:
        return False


def _is_valid_date(val: Any) -> bool:
    if val is None or val == "":
        return False
    try:
        datetime.strptime(str(val)[:10], "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _is_int(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if isinstance(val, int):
        return True
    if isinstance(val, str) and val.strip().lstrip("-").isdigit():
        return True
    return False


def validate_records_against_contract(
    records: list[dict[str, Any]],
    contract: dict[str, Any],
    *,
    fk_sets: dict[str, set[Any]] | None = None,
) -> list[ContractViolation]:
    """Validate row dictionaries against a loaded YAML contract."""
    violations: list[ContractViolation] = []
    name = str(contract.get("name", "unknown"))
    columns: dict[str, dict[str, Any]] = contract["columns"]
    pk_cols: list[str] = list(contract.get("primary_key", []))
    fk_sets = fk_sets or {}

    if not records:
        violations.append(ContractViolation(name, "non_empty", "Dataset has 0 records"))
        return violations

    present_cols = set(records[0].keys())
    expected_cols = set(columns.keys())
    missing = sorted(expected_cols - present_cols)
    if missing:
        violations.append(
            ContractViolation(name, "missing_columns", f"Missing required columns: {', '.join(missing)}")
        )
        return violations

    seen_pks: set[tuple[Any, ...]] = set()
    for idx, row in enumerate(records, start=1):
        for col_name, spec in columns.items():
            val = row.get(col_name)
            nullable = bool(spec.get("nullable", True))
            if val is None or val == "":
                if not nullable:
                    violations.append(ContractViolation(name, "not_null", f"Row {idx} column {col_name} is null"))
                continue

            col_type = spec.get("type", "string")
            if col_type == "integer":
                if not _is_int(val):
                    violations.append(ContractViolation(name, "type_integer", f"Row {idx} {col_name} invalid int"))
                else:
                    int_val = int(val)
                    if "min" in spec and int_val < int(spec["min"]):
                        violations.append(ContractViolation(name, "min_bound", f"Row {idx} {col_name} below min"))
            elif col_type == "timestamp":
                if not _is_valid_timestamp(val):
                    violations.append(ContractViolation(name, "type_timestamp", f"Row {idx} {col_name} invalid timestamp"))
            elif col_type == "date":
                if not _is_valid_date(val):
                    violations.append(ContractViolation(name, "type_date", f"Row {idx} {col_name} invalid date"))

            if "allowed" in spec and val not in spec["allowed"]:
                violations.append(ContractViolation(name, "enum_domain", f"Row {idx} {col_name} outside allowed enum"))

            if "references" in spec and spec["references"] in fk_sets:
                ref_table_col = spec["references"]
                lookup_val = int(val) if col_type == "integer" and _is_int(val) else val
                if lookup_val not in fk_sets[ref_table_col]:
                    violations.append(
                        ContractViolation(name, "foreign_key", f"Row {idx} {col_name} missing parent in {ref_table_col}")
                    )

        if pk_cols:
            pk = tuple(row.get(c) for c in pk_cols)
            if pk in seen_pks:
                violations.append(ContractViolation(name, "primary_key_unique", f"Duplicate primary key at row {idx}"))
            seen_pks.add(pk)

    return violations


def validate_jsonl_contract(
    jsonl_path: Path,
    contract_path: Path,
    *,
    fk_sets: dict[str, set[Any]] | None = None,
) -> list[ContractViolation]:
    records = [json.loads(line) for line in Path(jsonl_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return validate_records_against_contract(records, load_contract(contract_path), fk_sets=fk_sets)


def validate_csv_columns(csv_path: Path, required_columns: Iterable[str]) -> list[str]:
    with Path(csv_path).open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        present = set(reader.fieldnames or [])
    return sorted(set(required_columns) - present)
