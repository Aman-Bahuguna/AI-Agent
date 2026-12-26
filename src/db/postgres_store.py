"""PostgreSQL relational store (explicit in-memory SQLite for regression tests).

Enforces UNIQUE(technician_id, visit_date, time_slot) at the database level
so the same technician slot can NEVER be double-booked.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import date, timedelta
from typing import Any, Optional
from contextlib import contextmanager

from src.config import POSTGRES_DSN, SQL_DIR

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    phone         TEXT NOT NULL UNIQUE,
    address       TEXT NOT NULL,
    landmark      TEXT,
    language      TEXT NOT NULL DEFAULT 'en',
    do_not_call   INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS technicians (
    technician_id TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    skills        TEXT NOT NULL,
    zone          TEXT NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS visits (
    visit_id        TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    appliance       TEXT NOT NULL,
    issue_summary   TEXT,
    visit_date      TEXT NOT NULL,
    original_slot   TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'scheduled',
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS waiting_list (
    wait_id         TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    appliance       TEXT NOT NULL,
    issue_summary   TEXT NOT NULL,
    preferred_date  TEXT NOT NULL,
    preferred_slot  TEXT NOT NULL,
    priority        INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL DEFAULT 'waiting'
);

CREATE TABLE IF NOT EXISTS call_responses (
    response_id     TEXT PRIMARY KEY,
    visit_id        TEXT NOT NULL REFERENCES visits(visit_id),
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    dtmf_input      TEXT,
    outcome         TEXT NOT NULL,
    agent_reply     TEXT NOT NULL,
    recorded_at     TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS final_schedule (
    schedule_id     TEXT PRIMARY KEY,
    technician_id   TEXT NOT NULL REFERENCES technicians(technician_id),
    visit_id        TEXT NOT NULL UNIQUE REFERENCES visits(visit_id),
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    visit_date      TEXT NOT NULL,
    time_slot       TEXT NOT NULL,
    source          TEXT NOT NULL,
    decision_reason TEXT NOT NULL,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (technician_id, visit_date, time_slot)
);
"""


def tomorrow_iso() -> str:
    return (date.today() + timedelta(days=1)).isoformat()


class PostgresStore:
    """PostgreSQL for demos; explicit in-memory SQLite for isolated tests."""

    def __init__(self, dsn: str = POSTGRES_DSN):
        self.dsn = dsn
        self.backend = "sqlite"
        self._pg_conn = None
        self._sqlite_conn: Optional[sqlite3.Connection] = None
        self._transaction_depth = 0
        self._connect()

    def _connect(self) -> None:
        if self.dsn == "sqlite:///:memory:":
            self._sqlite_conn = sqlite3.connect(":memory:")
            self._sqlite_conn.row_factory = sqlite3.Row
            self._sqlite_conn.execute("PRAGMA foreign_keys = ON")
            self._sqlite_conn.executescript(SQLITE_SCHEMA)
            return
        try:
            import psycopg

            conn = psycopg.connect(self.dsn, connect_timeout=2, autocommit=True)
            self._pg_conn = conn
            self.backend = "postgresql"
            schema_sql = (SQL_DIR / "schema.sql").read_text(encoding="utf-8")
            with conn.cursor() as cur:
                cur.execute(schema_sql)
            return
        except Exception as exc:
            if self._pg_conn is not None:
                self._pg_conn.close()
            raise RuntimeError("PostgreSQL is required. Start the local database and check POSTGRES_DSN.") from exc

    def _ph(self) -> str:
        return "%s" if self.backend == "postgresql" else "?"

    def _execute(self, sql: str, params: tuple = ()) -> None:
        if self.backend == "postgresql":
            with self._pg_conn.cursor() as cur:
                cur.execute(sql, params)
        else:
            self._sqlite_conn.execute(sql, params)
            if not self._transaction_depth:
                self._sqlite_conn.commit()

    @contextmanager
    def transaction(self):
        """Keep each scheduling decision atomic, including waiting-list promotion."""
        if self.backend == "postgresql":
            with self._pg_conn.transaction():
                # Serialize assignment decisions across calls; constraints remain the last guard.
                with self._pg_conn.cursor() as cur:
                    cur.execute("LOCK TABLE final_schedule, waiting_list IN SHARE ROW EXCLUSIVE MODE")
                yield
        else:
            self._transaction_depth += 1
            try:
                with self._sqlite_conn:
                    yield
            finally:
                self._transaction_depth -= 1

    def customer_is_dnd(self, customer_id: str) -> bool:
        rows = self._fetchall(f"SELECT do_not_call FROM customers WHERE customer_id = {self._ph()}", (customer_id,))
        return bool(rows and rows[0]["do_not_call"])

    def visit_schedule(self, visit_id: str) -> Optional[dict]:
        rows = self._fetchall(f"SELECT * FROM final_schedule WHERE visit_id = {self._ph()}", (visit_id,))
        return rows[0] if rows else None

    def release_schedule(self, visit_id: str) -> None:
        self._execute(f"DELETE FROM final_schedule WHERE visit_id = {self._ph()}", (visit_id,))

    def _fetchall(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        if self.backend == "postgresql":
            with self._pg_conn.cursor() as cur:
                cur.execute(sql, params)
                cols = [d[0] for d in cur.description]
                # psycopg returns date/datetime objects; MongoDB and JSON outputs
                # need the same ISO strings used by graph state and offline tests.
                return [dict(zip(cols, (v.isoformat() if isinstance(v, date) else v for v in row)))
                        for row in cur.fetchall()]
        cur = self._sqlite_conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def reset_tables(self) -> None:
        for tbl in ("final_schedule", "call_responses", "waiting_list", "visits", "technicians", "customers"):
            self._execute(f"DELETE FROM {tbl}")

    def seed_data(self, mock_data: dict[str, Any], visit_date: str | None = None) -> str:
        vdate = visit_date or tomorrow_iso()
        ph = self._ph()
        self.reset_tables()

        for t in mock_data["technicians"]:
            self._execute(
                f"INSERT INTO technicians (technician_id, name, skills, zone, active) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph})",
                (t["technician_id"], t["name"], t["skills"], t["zone"], True if self.backend == "postgresql" else 1),
            )

        for c in mock_data["customers"]:
            self._execute(
                f"INSERT INTO customers (customer_id, name, phone, address, landmark, language, do_not_call) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})",
                (
                    c["customer_id"],
                    c["name"],
                    c["phone"],
                    c["address"],
                    c.get("landmark"),
                    c.get("language", "en"),
                    False if self.backend == "postgresql" else 0,
                ),
            )

        for v in mock_data["visits"]:
            self._execute(
                f"INSERT INTO visits (visit_id, customer_id, appliance, visit_date, original_slot, status) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})",
                (v["visit_id"], v["customer_id"], v["appliance"], vdate, v["original_slot"], "scheduled"),
            )

        for w in mock_data["waiting_list"]:
            self._execute(
                f"INSERT INTO waiting_list (wait_id, customer_id, appliance, issue_summary, preferred_date, preferred_slot, priority, status) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})",
                (
                    w["wait_id"],
                    w["customer_id"],
                    w["appliance"],
                    w["issue_summary"],
                    vdate,
                    w["preferred_slot"],
                    w["priority"],
                    "waiting",
                ),
            )
        return vdate

    def list_technicians(self) -> list[dict[str, Any]]:
        return self._fetchall("SELECT * FROM technicians ORDER BY technician_id")

    def list_visits(self, visit_date: str | None = None) -> list[dict[str, Any]]:
        vdate = visit_date or tomorrow_iso()
        ph = self._ph()
        return self._fetchall(
            f"SELECT v.*, c.name AS customer_name, c.phone, c.address, c.landmark, c.language, c.do_not_call "
            f"FROM visits v JOIN customers c ON c.customer_id = v.customer_id "
            f"WHERE v.visit_date = {ph} ORDER BY v.visit_id",
            (vdate,),
        )

    def get_booked_slots(self, visit_date: str, exclude_visit_id: str = "") -> set[tuple[str, str]]:
        ph = self._ph()
        rows = self._fetchall(
            f"SELECT technician_id, time_slot FROM final_schedule WHERE visit_date = {ph} AND visit_id <> {ph}",
            (visit_date, exclude_visit_id),
        )
        return {(r["technician_id"], r["time_slot"]) for r in rows}

    def save_call_response(
        self,
        visit_id: str,
        customer_id: str,
        dtmf_input: str,
        outcome: str,
        agent_reply: str,
    ) -> str:
        rid = f"CR-{uuid.uuid4().hex[:8]}"
        ph = self._ph()
        self._execute(
            f"INSERT INTO call_responses (response_id, visit_id, customer_id, dtmf_input, outcome, agent_reply) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})",
            (rid, visit_id, customer_id, dtmf_input, outcome, agent_reply),
        )
        return rid

    def update_visit_status(
        self,
        visit_id: str,
        status: str,
        issue_summary: Optional[str] = None,
    ) -> None:
        ph = self._ph()
        if issue_summary is not None:
            self._execute(
                f"UPDATE visits SET status = {ph}, issue_summary = {ph}, updated_at = CURRENT_TIMESTAMP "
                f"WHERE visit_id = {ph}",
                (status, issue_summary, visit_id),
            )
        else:
            self._execute(
                f"UPDATE visits SET status = {ph}, updated_at = CURRENT_TIMESTAMP WHERE visit_id = {ph}",
                (status, visit_id),
            )

    def update_customer_landmark(self, customer_id: str, landmark: str) -> None:
        ph = self._ph()
        self._execute(
            f"UPDATE customers SET landmark = {ph} WHERE customer_id = {ph}",
            (landmark, customer_id),
        )

    def mark_dnd(self, customer_id: str) -> None:
        ph = self._ph()
        val = True if self.backend == "postgresql" else 1
        self._execute(
            f"UPDATE customers SET do_not_call = {ph} WHERE customer_id = {ph}",
            (val, customer_id),
        )

    def assign_schedule(
        self,
        technician_id: str,
        visit_id: str,
        customer_id: str,
        visit_date: str,
        time_slot: str,
        source: str,
        decision_reason: str,
    ) -> str:
        """Insert into final_schedule; raises IntegrityError on double-booking."""
        sid = f"SCH-{uuid.uuid4().hex[:8]}"
        ph = self._ph()
        self._execute(
            f"INSERT INTO final_schedule "
            f"(schedule_id, technician_id, visit_id, customer_id, visit_date, time_slot, source, decision_reason) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}) "
            "ON CONFLICT (visit_id) DO UPDATE SET technician_id=excluded.technician_id, "
            "visit_date=excluded.visit_date, time_slot=excluded.time_slot, "
            "decision_reason=excluded.decision_reason",
            (sid, technician_id, visit_id, customer_id, visit_date, time_slot, source, decision_reason),
        )
        return sid

    def find_matching_waitlist(self, visit_date: str, preferred_slot: str) -> Optional[dict[str, Any]]:
        ph = self._ph()
        rows = self._fetchall(
            f"SELECT w.*, c.name AS customer_name, c.phone, c.address, c.landmark "
            f"FROM waiting_list w JOIN customers c ON c.customer_id = w.customer_id "
            f"WHERE w.status = 'waiting' AND NOT c.do_not_call AND w.preferred_date = {ph} AND w.preferred_slot = {ph} "
            f"ORDER BY w.priority ASC LIMIT 1",
            (visit_date, preferred_slot),
        )
        if rows:
            return rows[0]
        return None

    def promote_waitlist_to_schedule(
        self,
        wait_row: dict[str, Any],
        technician_id: str,
        visit_date: str,
        time_slot: str,
        reason: str,
    ) -> str:
        ph = self._ph()
        visit_id = f"V-{wait_row['wait_id']}"
        self._execute(
            f"INSERT INTO visits (visit_id, customer_id, appliance, issue_summary, visit_date, original_slot, status) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'confirmed')",
            (
                visit_id,
                wait_row["customer_id"],
                wait_row["appliance"],
                wait_row["issue_summary"],
                visit_date,
                time_slot,
            ),
        )
        self._execute(
            f"UPDATE waiting_list SET status = 'assigned' WHERE wait_id = {ph}",
            (wait_row["wait_id"],),
        )
        return self.assign_schedule(
            technician_id=technician_id,
            visit_id=visit_id,
            customer_id=wait_row["customer_id"],
            visit_date=visit_date,
            time_slot=time_slot,
            source="waitlist",
            decision_reason=reason,
        )

    def get_tomorrow_schedule_by_technician(self, visit_date: str | None = None) -> list[dict[str, Any]]:
        vdate = visit_date or tomorrow_iso()
        ph = self._ph()
        return self._fetchall(
            f"""
            SELECT
                t.technician_id,
                t.name AS technician_name,
                t.zone,
                fs.visit_date,
                fs.time_slot,
                fs.visit_id,
                c.name AS customer_name,
                c.phone,
                v.appliance,
                COALESCE(v.issue_summary, 'Pending details') AS issue_summary,
                COALESCE(c.landmark, 'N/A') AS landmark,
                fs.source,
                fs.decision_reason
            FROM final_schedule fs
            JOIN technicians t ON t.technician_id = fs.technician_id
            JOIN visits v ON v.visit_id = fs.visit_id
            JOIN customers c ON c.customer_id = fs.customer_id
            WHERE fs.visit_date = {ph}
            ORDER BY t.name, fs.time_slot
            """,
            (vdate,),
        )

    def close(self) -> None:
        if self._pg_conn is not None:
            self._pg_conn.close()
        if self._sqlite_conn is not None:
            self._sqlite_conn.close()
