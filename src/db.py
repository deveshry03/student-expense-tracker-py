from __future__ import annotations

import os
from pathlib import Path
import sqlite3

from ledger import (
    LedgerTransaction,
    StudentSettings,
    TrackerState,
    clamp_allowance_day,
    create_default_settings,
)


def resolve_data_dir(custom_dir: str | Path | None = None) -> Path:
    """Resolve the writable app data directory for offline SQLite storage."""
    if custom_dir is not None:
        path = Path(custom_dir)
    else:
        env_dir = os.getenv("FLET_APP_STORAGE_DATA")
        if env_dir:
            path = Path(env_dir)
        else:
            path = Path.home() / ".pocketguard_student"
    path.mkdir(parents=True, exist_ok=True)
    return path


class PocketGuardDB:
    """Offline SQLite persistence for PocketGuard settings, ledger, and credited months."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    student_name TEXT NOT NULL,
                    currency_symbol TEXT NOT NULL,
                    currency_code TEXT NOT NULL,
                    monthly_allowance REAL NOT NULL,
                    emergency_split_mode TEXT NOT NULL,
                    emergency_split_value REAL NOT NULL,
                    allowance_day INTEGER NOT NULL,
                    last_allowance_received_date TEXT NOT NULL DEFAULT '',
                    auto_credit_allowance INTEGER NOT NULL,
                    allowance_start_month TEXT NOT NULL,
                    emergency_goal REAL NOT NULL,
                    onboarding_complete INTEGER NOT NULL,
                    theme_mode TEXT NOT NULL DEFAULT 'dark'
                )
                """
            )
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(settings)").fetchall()
            }
            if "theme_mode" not in cols:
                conn.execute(
                    "ALTER TABLE settings ADD COLUMN theme_mode TEXT NOT NULL DEFAULT 'dark'"
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions (
                    id TEXT PRIMARY KEY,
                    sort_order INTEGER NOT NULL,
                    account TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    note TEXT NOT NULL,
                    date TEXT NOT NULL,
                    cycle_month TEXT,
                    group_id TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS credited_months (
                    month_key TEXT PRIMARY KEY
                )
                """
            )
            conn.commit()

    def load_state(self) -> TrackerState:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
            if row is None:
                settings = create_default_settings()
            else:
                settings = StudentSettings(
                    student_name=row["student_name"],
                    currency_symbol=row["currency_symbol"],
                    currency_code=row["currency_code"],
                    monthly_allowance=float(row["monthly_allowance"]),
                    emergency_split_mode=row["emergency_split_mode"],
                    emergency_split_value=float(row["emergency_split_value"]),
                    allowance_day=clamp_allowance_day(int(row["allowance_day"])),
                    last_allowance_received_date=row["last_allowance_received_date"] or "",
                    auto_credit_allowance=bool(row["auto_credit_allowance"]),
                    allowance_start_month=row["allowance_start_month"],
                    emergency_goal=float(row["emergency_goal"]),
                    onboarding_complete=bool(row["onboarding_complete"]),
                    theme_mode=(
                        row["theme_mode"]
                        if "theme_mode" in row.keys() and row["theme_mode"] in ("dark", "light")
                        else "dark"
                    ),
                )

            tx_rows = conn.execute(
                "SELECT * FROM transactions ORDER BY sort_order ASC"
            ).fetchall()
            transactions = [
                LedgerTransaction(
                    id=r["id"],
                    account=r["account"],
                    direction=r["direction"],
                    kind=r["kind"],
                    amount=float(r["amount"]),
                    category=r["category"],
                    note=r["note"],
                    date=r["date"],
                    cycle_month=r["cycle_month"],
                    group_id=r["group_id"],
                    created_at=r["created_at"],
                )
                for r in tx_rows
            ]

            month_rows = conn.execute(
                "SELECT month_key FROM credited_months ORDER BY month_key ASC"
            ).fetchall()
            credited_months = [r["month_key"] for r in month_rows]

        return TrackerState(
            settings=settings,
            transactions=transactions,
            credited_months=credited_months,
        )

    def save_state(self, state: TrackerState) -> None:
        s = state.settings
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (
                    id, student_name, currency_symbol, currency_code,
                    monthly_allowance, emergency_split_mode, emergency_split_value,
                    allowance_day, last_allowance_received_date,
                    auto_credit_allowance, allowance_start_month,
                    emergency_goal, onboarding_complete, theme_mode
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    student_name = excluded.student_name,
                    currency_symbol = excluded.currency_symbol,
                    currency_code = excluded.currency_code,
                    monthly_allowance = excluded.monthly_allowance,
                    emergency_split_mode = excluded.emergency_split_mode,
                    emergency_split_value = excluded.emergency_split_value,
                    allowance_day = excluded.allowance_day,
                    last_allowance_received_date = excluded.last_allowance_received_date,
                    auto_credit_allowance = excluded.auto_credit_allowance,
                    allowance_start_month = excluded.allowance_start_month,
                    emergency_goal = excluded.emergency_goal,
                    onboarding_complete = excluded.onboarding_complete,
                    theme_mode = excluded.theme_mode
                """,
                (
                    s.student_name,
                    s.currency_symbol,
                    s.currency_code,
                    float(s.monthly_allowance),
                    s.emergency_split_mode,
                    float(s.emergency_split_value),
                    clamp_allowance_day(s.allowance_day),
                    s.last_allowance_received_date or "",
                    1 if s.auto_credit_allowance else 0,
                    s.allowance_start_month,
                    float(s.emergency_goal),
                    1 if s.onboarding_complete else 0,
                    s.theme_mode if s.theme_mode in ("dark", "light") else "dark",
                ),
            )

            conn.execute("DELETE FROM transactions")
            conn.executemany(
                """
                INSERT INTO transactions (
                    id, sort_order, account, direction, kind, amount,
                    category, note, date, cycle_month, group_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        tx.id,
                        idx,
                        tx.account,
                        tx.direction,
                        tx.kind,
                        float(tx.amount),
                        tx.category,
                        tx.note,
                        tx.date,
                        tx.cycle_month,
                        tx.group_id,
                        tx.created_at,
                    )
                    for idx, tx in enumerate(state.transactions)
                ],
            )

            conn.execute("DELETE FROM credited_months")
            conn.executemany(
                "INSERT INTO credited_months (month_key) VALUES (?)",
                [(m,) for m in state.credited_months],
            )
            conn.commit()
