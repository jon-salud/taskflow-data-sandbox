"""PII and secret leakage scanner for CSV/JSONL fixtures, DuckDB tables, and pytest/CI logs."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import duckdb

from .seed_oltp import CANARY_EMAILS

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\b555-01\d{2}-\d{4}\b")
TAX_ID_RE = re.compile(r"\b900-00-\d{4}\b")
IPV4_HOST_RE = re.compile(r"\b198\.51\.100\.(?!0/24\b)\d{1,3}\b")
BASE64_EMAIL_PREFIX = base64.urlsafe_b64encode(b"canary.").decode("ascii")[:8]


@dataclass(frozen=True)
class PiiFinding:
    location: str
    category: str
    sample: str


def scan_text_for_pii(text: str, *, location: str, extra_canaries: Iterable[str] = ()) -> list[PiiFinding]:
    """Scan arbitrary text (CSV, JSONL, logs, tracebacks) for plaintext PII or reversible tokens."""
    findings: list[PiiFinding] = []
    for canary in (*CANARY_EMAILS, *extra_canaries):
        if canary and canary in text:
            findings.append(PiiFinding(location, "canary_pii", "<redacted-canary>"))
    if EMAIL_RE.search(text):
        findings.append(PiiFinding(location, "email_address", "<redacted-email>"))
    if PHONE_RE.search(text):
        findings.append(PiiFinding(location, "phone_number", "<redacted-phone>"))
    if TAX_ID_RE.search(text):
        findings.append(PiiFinding(location, "tax_id", "<redacted-tax-id>"))
    if IPV4_HOST_RE.search(text):
        findings.append(PiiFinding(location, "raw_ipv4_host", "<redacted-ip>"))
    if BASE64_EMAIL_PREFIX in text:
        findings.append(PiiFinding(location, "weak_base64_mask", "<redacted-base64>"))
    return findings


def scan_file_for_pii(path: Path) -> list[PiiFinding]:
    content = Path(path).read_text(encoding="utf-8")
    return scan_text_for_pii(content, location=str(Path(path).name))


def scan_duckdb_for_pii(
    duckdb_path: Path,
    *,
    allowed_restricted_schemas: Iterable[str] = ("restricted_pii",),
) -> list[PiiFinding]:
    """Scan all non-restricted DuckDB schemas (including dbt_test__audit / store_failures) for PII."""
    allowed = set(allowed_restricted_schemas)
    findings: list[PiiFinding] = []
    conn = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        tables = conn.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type = 'BASE TABLE'
            ORDER BY table_schema, table_name
            """
        ).fetchall()
        for schema_name, table_name in tables:
            if schema_name in allowed:
                continue
            cols = [
                r[0]
                for r in conn.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = ? AND table_name = ?
                    """,
                    [schema_name, table_name],
                ).fetchall()
            ]
            if not cols:
                continue
            rows = conn.execute(f'SELECT * FROM "{schema_name}"."{table_name}"').fetchall()
            for row in rows:
                joined = " | ".join(str(v) for v in row if v is not None)
                findings.extend(
                    scan_text_for_pii(joined, location=f"{schema_name}.{table_name}")
                )
    finally:
        conn.close()
    return findings


def scan_for_pii(target: Path) -> list[PiiFinding]:
    """Dispatch scanner to DuckDB database or text/CSV/JSONL/XML file."""
    target = Path(target)
    if target.suffix == ".duckdb":
        return scan_duckdb_for_pii(target)
    return scan_file_for_pii(target)
