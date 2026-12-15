"""Deterministic SQLite OLTP + CSV/JSONL seeder for TaskFlow Data Sandbox."""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from faker import Faker

from .bug_modes import active_bug_modes

CANARY_EMAILS = (
    "canary.billing.audit@example.invalid",
    "canary.privacy.test@example.invalid",
)

PLAN_PRICES_CENTS = {
    "starter": 2900,
    "pro": 7900,
    "enterprise": 24900,
}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def seed_oltp(
    output_dir: Path,
    *,
    seed: int = 42,
    bug_modes: Iterable[str] | None = None,
) -> dict[str, Path]:
    """Create deterministic SQLite OLTP database and CSV/JSONL drops under output_dir."""
    modes = active_bug_modes(bug_modes)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    sqlite_path = output_dir / "taskflow_oltp.sqlite"
    if sqlite_path.exists():
        sqlite_path.unlink()

    fake = Faker("en_US")
    fake.seed_instance(seed)

    conn = sqlite3.connect(sqlite_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(
        """
        CREATE TABLE restricted_pii_users (
            user_id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            phone TEXT NOT NULL,
            tax_id TEXT NOT NULL,
            signup_ip TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE workspaces (
            workspace_id INTEGER PRIMARY KEY,
            owner_user_id INTEGER NOT NULL,
            workspace_name TEXT NOT NULL,
            tier TEXT NOT NULL,
            country_code TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (owner_user_id) REFERENCES restricted_pii_users(user_id)
        );

        CREATE TABLE workspace_seats (
            seat_id INTEGER PRIMARY KEY,
            workspace_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            assigned_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id),
            FOREIGN KEY (user_id) REFERENCES restricted_pii_users(user_id)
        );

        CREATE TABLE subscriptions (
            subscription_id INTEGER PRIMARY KEY,
            workspace_id INTEGER NOT NULL,
            plan_name TEXT NOT NULL,
            mrr_cents INTEGER NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            canceled_at TEXT,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id)
        );

        CREATE TABLE customer_tier_history (
            history_id INTEGER PRIMARY KEY,
            workspace_id INTEGER NOT NULL,
            plan_name TEXT NOT NULL,
            account_segment TEXT NOT NULL,
            effective_from TEXT NOT NULL,
            effective_to TEXT,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id)
        );

        CREATE TABLE invoices (
            invoice_id INTEGER PRIMARY KEY,
            workspace_id INTEGER NOT NULL,
            subscription_id INTEGER NOT NULL,
            billing_period TEXT NOT NULL,
            issued_at TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            currency TEXT NOT NULL,
            status TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id),
            FOREIGN KEY (subscription_id) REFERENCES subscriptions(subscription_id)
        );

        CREATE TABLE refunds (
            refund_id INTEGER PRIMARY KEY,
            invoice_id INTEGER NOT NULL,
            workspace_id INTEGER NOT NULL,
            refund_cents INTEGER NOT NULL,
            refunded_at TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            reason TEXT NOT NULL,
            FOREIGN KEY (invoice_id) REFERENCES invoices(invoice_id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id)
        );
        """
    )

    base_dt = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    countries = ("US", "CA", "GB", "DE")
    roles = ("owner", "admin", "member", "viewer")

    users_rows = []
    for uid in range(1, 31):
        if uid <= 2:
            email = CANARY_EMAILS[uid - 1]
            full_name = f"Canary User {uid}"
        else:
            full_name = fake.name()
            email = f"user{uid}.{fake.user_name()}@taskflow-demo.invalid"
        users_rows.append(
            (
                uid,
                full_name,
                email,
                f"555-01{uid:02d}-{1000 + uid}",
                f"900-00-{1000 + uid}",
                f"198.51.100.{uid}",
                _iso(base_dt + timedelta(days=uid % 10)),
            )
        )
    conn.executemany(
        "INSERT INTO restricted_pii_users VALUES (?, ?, ?, ?, ?, ?, ?)",
        users_rows,
    )

    workspaces_rows = []
    seats_rows = []
    seat_id = 1
    tiers = ("starter", "pro", "enterprise")
    for wid in range(1, 16):
        owner_uid = wid
        tier = tiers[(wid - 1) % len(tiers)]
        workspaces_rows.append(
            (
                wid,
                owner_uid,
                f"{fake.company()} Workspace",
                tier,
                countries[(wid - 1) % len(countries)],
                _iso(base_dt + timedelta(days=wid)),
            )
        )
        # Multiple seats per workspace so naive workspace-to-seat joins cause fan-out!
        seat_count = 3 if wid <= 8 else 2
        for s_idx in range(seat_count):
            member_uid = ((wid + s_idx - 1) % 30) + 1
            seats_rows.append(
                (
                    seat_id,
                    wid,
                    member_uid,
                    roles[s_idx % len(roles)],
                    _iso(base_dt + timedelta(days=wid, hours=s_idx)),
                )
            )
            seat_id += 1
    conn.executemany("INSERT INTO workspaces VALUES (?, ?, ?, ?, ?, ?)", workspaces_rows)
    conn.executemany("INSERT INTO workspace_seats VALUES (?, ?, ?, ?, ?)", seats_rows)

    subs_rows = []
    history_rows = []
    sub_id = 1
    hist_id = 1
    for wid in range(1, 16):
        plan = tiers[(wid - 1) % len(tiers)]
        mrr = PLAN_PRICES_CENTS[plan]
        # Workspaces 11-12 churned; workspaces 1-10 have NULL canceled_at (triggers NOT IN trap!)
        canceled_at = _iso(base_dt + timedelta(days=45)) if wid in (11, 12) else None
        status = "canceled" if canceled_at else "active"
        subs_rows.append(
            (
                sub_id,
                wid,
                plan,
                mrr,
                status,
                _iso(base_dt + timedelta(days=wid)),
                canceled_at,
                _iso(base_dt + timedelta(days=50)),
            )
        )
        sub_id += 1

        # Multi-plan upgrade history for workspaces 1-4 (feeds SCD2 and mid-cycle MRR checks)
        if wid <= 4:
            upgrade_dt = base_dt + timedelta(days=20)
            history_rows.append(
                (
                    hist_id,
                    wid,
                    "starter",
                    "smb",
                    _iso(base_dt + timedelta(days=wid)),
                    _iso(upgrade_dt),
                )
            )
            hist_id += 1
            history_rows.append(
                (
                    hist_id,
                    wid,
                    "pro",
                    "mid_market",
                    _iso(upgrade_dt),
                    None,
                )
            )
            hist_id += 1
            # Upgraded second subscription in month 2 (old sub canceled on day 20)
            subs_rows.append(
                (
                    sub_id,
                    wid,
                    "pro",
                    PLAN_PRICES_CENTS["pro"],
                    "active",
                    _iso(upgrade_dt),
                    None,
                    _iso(base_dt + timedelta(days=50)),
                )
            )
            # Mark initial subscription for wid 1-4 as canceled on upgrade_dt
            prev = list(subs_rows[-2])
            prev[4] = "canceled"
            prev[6] = _iso(upgrade_dt)
            subs_rows[-2] = tuple(prev)
            sub_id += 1
        else:
            history_rows.append(
                (
                    hist_id,
                    wid,
                    plan,
                    "enterprise" if plan == "enterprise" else "smb",
                    _iso(base_dt + timedelta(days=wid)),
                    None,
                )
            )
            hist_id += 1

    conn.executemany("INSERT INTO subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", subs_rows)
    conn.executemany("INSERT INTO customer_tier_history VALUES (?, ?, ?, ?, ?, ?)", history_rows)

    invoices_rows = []
    inv_id = 1
    # Generate 24 invoices across Jan and Feb 2026 including boundary timestamps and odd cents
    for wid in range(1, 16):
        w_subs = [s for s in subs_rows if s[1] == wid]
        primary_sub = w_subs[-1]
        # Jan 2026 invoice (some at 23:30 UTC boundary to catch tz-utc-shift)
        jan_dt = datetime(2026, 1, 15, 23, 30, 0, tzinfo=timezone.utc) if wid % 3 == 0 else datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc)
        odd_cent = 33 if wid % 2 == 1 else 67  # Forces float-rounding-drift when using DOUBLE / 100.0
        invoices_rows.append(
            (
                inv_id,
                wid,
                primary_sub[0],
                "2026-01-01",
                _iso(jan_dt),
                primary_sub[3] + odd_cent,
                "USD" if wid % 4 != 0 else "EUR",
                "paid",
                _iso(jan_dt + timedelta(hours=1)),
            )
        )
        inv_id += 1

        # Feb 2026 invoice (exact watermark boundary 2026-02-10T00:00:00Z on wid 1-5)
        if wid <= 10:
            feb_dt = (
                datetime(2026, 2, 10, 0, 0, 0, tzinfo=timezone.utc)
                if wid <= 5
                else datetime(2026, 2, 12, 14, 0, 0, tzinfo=timezone.utc)
            )
            invoices_rows.append(
                (
                    inv_id,
                    wid,
                    primary_sub[0],
                    "2026-02-01",
                    _iso(feb_dt),
                    primary_sub[3] + odd_cent,
                    "USD" if wid % 4 != 0 else "EUR",
                    "paid" if wid != 9 else "open",
                    _iso(feb_dt),
                )
            )
            inv_id += 1

    conn.executemany("INSERT INTO invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", invoices_rows)

    # Refunds including 2 late-arriving refunds (refunded in Jan, recorded 4 days after Feb watermark)
    refunds_rows = [
        (1, 1, 1, 1200, "2026-01-20T12:00:00Z", "2026-01-20T12:05:00Z", "proration"),
        (2, 2, 2, 1500, "2026-01-25T16:00:00Z", "2026-02-14T09:00:00Z", "late_billing_adjustment"),
        (3, 4, 4, 2900, "2026-01-28T18:00:00Z", "2026-02-14T11:30:00Z", "late_chargeback"),
    ]
    conn.executemany("INSERT INTO refunds VALUES (?, ?, ?, ?, ?, ?, ?)", refunds_rows)
    conn.commit()
    conn.close()

    # Raw JSONL usage events drop
    events_path = output_dir / "usage_events.jsonl"
    event_types = ("task_created", "task_completed", "export_run", "seat_invited")
    base_event_dt = datetime(2026, 2, 14, 10, 0, 0, tzinfo=timezone.utc)
    if "stale-freshness-sla" in modes:
        # 5 days stale compared to pipeline reference date 2026-02-14
        base_event_dt = datetime(2026, 2, 9, 10, 0, 0, tzinfo=timezone.utc)

    event_count = 14 if "volume-drop-anomaly" in modes else 45
    with events_path.open("w", encoding="utf-8") as fh:
        for idx in range(1, event_count + 1):
            wid = ((idx - 1) % 15) + 1
            if "orphan-fk-records" in modes and idx in (5, 12):
                wid = 9999
            record = {
                "event_id": f"evt_{idx:04d}",
                "workspace_id": wid,
                "event_type": event_types[(idx - 1) % len(event_types)],
                "event_ts": "not-a-date" if ("silent-null-coercion" in modes and idx in (3, 9)) else _iso(base_event_dt + timedelta(minutes=idx * 5)),
                "units": (idx % 5) + 1,
            }
            fh.write(json.dumps(record) + "\n")

    # Raw CSV billing adjustment drop
    csv_path = output_dir / "billing_adjustments.csv"
    amount_col = "invoice_total_cents" if "column-rename-drift" in modes else "amount_cents"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["adjustment_id", "invoice_id", "workspace_id", amount_col, "currency", "recorded_at"],
        )
        writer.writeheader()
        for idx in range(1, 6):
            wid = idx
            if "orphan-fk-records" in modes and idx == 3:
                wid = 8888
            writer.writerow(
                {
                    "adjustment_id": f"adj_{idx:03d}",
                    "invoice_id": idx,
                    "workspace_id": wid,
                    amount_col: 500 * idx,
                    "currency": "USD",
                    "recorded_at": _iso(base_event_dt + timedelta(hours=idx)),
                }
            )

    return {
        "sqlite": sqlite_path,
        "usage_events": events_path,
        "billing_adjustments": csv_path,
    }
