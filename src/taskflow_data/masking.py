"""Salted HMAC tokenization and synthetic safe_dev fixture builder."""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import sqlite3
from pathlib import Path
from typing import Iterable

from faker import Faker

from .bug_modes import active_bug_modes


def salted_hmac_token(value: str, salt: str, *, prefix: str = "tok") -> str:
    """Irreversible deterministic HMAC-SHA256 surrogate token."""
    digest = hmac.new(salt.encode("utf-8"), value.strip().lower().encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{prefix}_{digest[:24]}"


def _weak_reversible_mask(value: str) -> str:
    """Deliberately insecure reversible/unsalted transform used only for weak-reversible-mask bug mode."""
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii")


def ip_to_subnet24(ip_addr: str) -> str:
    """Generalize IPv4 address to /24 subnet for k-anonymity."""
    parts = ip_addr.split(".")
    if len(parts) != 4:
        return "0.0.0.0/24"
    return f"{parts[0]}.{parts[1]}.{parts[2]}.0/24"


def export_safe_dev_users(
    sqlite_path: Path,
    output_csv: Path,
    *,
    salt: str = "taskflow-sandbox-dev-salt-v1",
    seed: int = 42,
    bug_modes: Iterable[str] | None = None,
) -> Path:
    """Export restricted_pii_users into a masked/synthetic safe_dev CSV fixture."""
    modes = active_bug_modes(bug_modes)
    output_csv = Path(output_csv)
    output_csv.parent.mkdir(parents=True, exist_ok=True)

    fake = Faker("en_US")
    fake.seed_instance(seed + 100)

    conn = sqlite3.connect(sqlite_path)
    rows = conn.execute(
        "SELECT user_id, full_name, email, phone, tax_id, signup_ip, created_at "
        "FROM restricted_pii_users ORDER BY user_id"
    ).fetchall()
    conn.close()

    with output_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["user_id", "display_alias", "email_token", "phone_last4", "tax_token", "subnet_24", "created_at"],
        )
        writer.writeheader()
        for user_id, full_name, email, phone, tax_id, signup_ip, created_at in rows:
            if "raw-pii-in-fixtures" in modes:
                display_alias = full_name
                email_token = email
                phone_val = phone
                tax_token = tax_id
                subnet_val = signup_ip
            elif "weak-reversible-mask" in modes:
                display_alias = f"Synthetic Member {user_id}"
                email_token = _weak_reversible_mask(email)
                phone_val = hashlib.md5(phone.encode("utf-8")).hexdigest()
                tax_token = hashlib.md5(tax_id.encode("utf-8")).hexdigest()
                subnet_val = ip_to_subnet24(signup_ip)
            else:
                display_alias = f"Member {user_id:04d} ({fake.word().title()})"
                email_token = salted_hmac_token(email, salt, prefix="em")
                phone_val = f"***-***-{phone[-4:]}"
                tax_token = salted_hmac_token(tax_id, salt, prefix="tx")
                subnet_val = ip_to_subnet24(signup_ip)

            writer.writerow(
                {
                    "user_id": user_id,
                    "display_alias": display_alias,
                    "email_token": email_token,
                    "phone_last4": phone_val,
                    "tax_token": tax_token,
                    "subnet_24": subnet_val,
                    "created_at": created_at,
                }
            )

    return output_csv
