"""Local persistence for Twin config, demo calendar, approvals, and audit log."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src.models import AuditEntry, CalendarEvent, TwinConfig


class TwinStorage:
    """Persists configuration, demo calendar events, pending plans, and audit logs."""

    def __init__(self, data_dir: str | Path = "data") -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "twin_config.json"
        self.calendar_path = self.data_dir / "demo_calendar.json"
        self.plans_path = self.data_dir / "action_plans.json"
        self.db_path = self.data_dir / "audit.db"
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    sender_email TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    category TEXT NOT NULL,
                    urgency TEXT NOT NULL,
                    action_taken TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    calendar_diff TEXT NOT NULL,
                    reply_text TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def load_config(self, default_factory: Any = None) -> TwinConfig:
        if not self.config_path.exists():
            cfg = default_factory() if default_factory else TwinConfig()
            self.save_config(cfg)
            return cfg
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        return TwinConfig.from_dict(raw)

    def save_config(self, config: TwinConfig) -> None:
        self.config_path.write_text(
            json.dumps(config.to_dict(), indent=2), encoding="utf-8"
        )

    def load_demo_events(self, default_factory: Any = None) -> list[CalendarEvent]:
        if not self.calendar_path.exists():
            events = default_factory() if default_factory else []
            self.save_demo_events(events)
            return events
        raw = json.loads(self.calendar_path.read_text(encoding="utf-8"))
        return [CalendarEvent.from_dict(item) for item in raw]

    def save_demo_events(self, events: list[CalendarEvent]) -> None:
        self.calendar_path.write_text(
            json.dumps([e.to_dict() for e in events], indent=2), encoding="utf-8"
        )

    def load_plans(self) -> list[dict[str, Any]]:
        if not self.plans_path.exists():
            return []
        return json.loads(self.plans_path.read_text(encoding="utf-8"))

    def save_plans(self, plans: list[dict[str, Any]]) -> None:
        self.plans_path.write_text(json.dumps(plans, indent=2), encoding="utf-8")

    def append_audit(self, entry: AuditEntry) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO audit_log (
                    id, timestamp, plan_id, sender_email, subject, category,
                    urgency, action_taken, status, reason, calendar_diff, reply_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.id,
                    entry.timestamp,
                    entry.plan_id,
                    entry.sender_email,
                    entry.subject,
                    entry.category,
                    entry.urgency,
                    entry.action_taken,
                    entry.status,
                    entry.reason,
                    entry.calendar_diff,
                    entry.reply_text,
                ),
            )
            conn.commit()

    def list_audit(self, limit: int = 100) -> list[AuditEntry]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, timestamp, plan_id, sender_email, subject, category,
                       urgency, action_taken, status, reason, calendar_diff, reply_text
                FROM audit_log
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            AuditEntry(
                id=r[0],
                timestamp=r[1],
                plan_id=r[2],
                sender_email=r[3],
                subject=r[4],
                category=r[5],
                urgency=r[6],
                action_taken=r[7],
                status=r[8],
                reason=r[9],
                calendar_diff=r[10],
                reply_text=r[11],
            )
            for r in rows
        ]

    def reset_all(self, config: TwinConfig, events: list[CalendarEvent]) -> None:
        self.save_config(config)
        self.save_demo_events(events)
        self.save_plans([])
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM audit_log")
            conn.commit()
