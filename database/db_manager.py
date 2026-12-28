"""Relational source of truth and document audit store for the simulated service."""
from __future__ import annotations

import json
import os
import threading
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from pymongo import MongoClient
from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, ForeignKey, Integer, MetaData, String, Table,
    Text, UniqueConstraint, URL, create_engine, delete, insert, select, update,
)
from sqlalchemy.exc import IntegrityError

load_dotenv()
SLOTS = ("09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00")
IST = ZoneInfo("Asia/Kolkata")
metadata = MetaData()

customers = Table("customers", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(100), nullable=False),
    Column("opt_out", Boolean, nullable=False, default=False))
technicians = Table("technicians", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(100), nullable=False))
visits = Table("visits", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("customer_id", ForeignKey("customers.id"), nullable=False),
    Column("visit_date", Date, nullable=False),
    Column("status", String(40), nullable=False),
    Column("problem", Text, nullable=False, default=""),
    Column("landmark", Text, nullable=False, default=""),
    Column("reason", Text, nullable=False, default=""),
    UniqueConstraint("customer_id", "visit_date", name="uq_customer_visit_day"))
schedule = Table("final_schedule", metadata,
    Column("visit_id", ForeignKey("visits.id"), primary_key=True),
    Column("technician_id", ForeignKey("technicians.id"), nullable=False),
    Column("visit_date", Date, nullable=False),
    Column("slot", String(20), nullable=False),
    CheckConstraint("slot IN ('09:00-11:00','11:00-13:00','14:00-16:00','16:00-18:00')",
                    name="ck_canonical_slot"),
    UniqueConstraint("technician_id", "visit_date", "slot",
                     name="uq_technician_date_slot"))
waitlist = Table("waiting_list", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("customer_id", ForeignKey("customers.id"), nullable=False),
    Column("visit_date", Date, nullable=False),
    Column("preferred_slot", String(20), nullable=False),
    Column("problem", Text, nullable=False),
    Column("landmark", Text, nullable=False),
    Column("status", String(20), nullable=False, default="waiting"),
    UniqueConstraint("customer_id", "visit_date", name="uq_waitlist_customer_day"))
events = Table("call_responses", metadata,
    Column("id", String(36), primary_key=True),
    Column("call_id", String(36), nullable=False),
    Column("visit_id", ForeignKey("visits.id"), nullable=False),
    Column("received_at", String(40), nullable=False),
    Column("raw_input", Text, nullable=False),
    Column("outcome", String(40), nullable=False),
    Column("reason", Text, nullable=False))
guard = Table("schedule_guard", metadata,
    Column("id", Integer, primary_key=True),
    Column("revision", Integer, nullable=False, default=0))

def env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"true", "1", "yes", "on"}

def tomorrow():
    return datetime.now(IST).date() + timedelta(days=1)

def row_dict(row):
    return dict(row._mapping) if row is not None else None

class DBManager:
    """One relational transaction per scheduling action; JSON fallback is single-process."""

    def __init__(self, use_mock: bool | None = None, data_dir: str | Path | None = None):
        self.day = tomorrow()
        self.root = Path(data_dir or os.getenv("DATA_DIR", "data")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.log_path = self.root / "call_logs.json"
        self._json_lock = threading.RLock()
        self.mongo = None
        self.collection = None
        self.mode = "mock"
        mock = env_bool("USE_MOCK_DB", True) if use_mock is None else use_mock
        if not mock:
            engine = None
            mongo = None
            try:
                uri = os.environ["POSTGRES_URI"]
                if uri.startswith("postgres://"):
                    uri = uri.replace("postgres://", "postgresql+psycopg2://", 1)
                engine = create_engine(uri, pool_pre_ping=True,
                                       connect_args={"connect_timeout": 3})
                if engine.dialect.name != "postgresql":
                    raise ValueError("POSTGRES_URI must be PostgreSQL")
                with engine.connect() as conn:
                    conn.exec_driver_sql("SELECT 1")
                mongo = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=3000,
                                    connectTimeoutMS=3000, socketTimeoutMS=3000)
                mongo.admin.command("ping")
                self.engine = engine
                self.mongo = mongo
                self.collection = mongo[os.getenv("MONGO_DB", "shramii")]["call_logs"]
                # Validate both data stores before any seed writes.
                self.collection.find_one({})
                self.mode = "live"
            except Exception as exc:
                if engine is not None:
                    engine.dispose()
                if mongo is not None:
                    mongo.close()
                self.mongo = self.collection = None
                warnings.warn(f"Live DB startup failed ({type(exc).__name__}); using SQLite + JSON.",
                              RuntimeWarning)
        if self.mode == "mock":
            self.engine = create_engine(URL.create("sqlite", database=str(self.root / "bookings.sqlite3")),
                                        connect_args={"timeout": 15})
            from sqlalchemy import event
            @event.listens_for(self.engine, "connect")
            def sqlite_fk(dbapi, _):
                dbapi.execute("PRAGMA foreign_keys=ON")
        metadata.create_all(self.engine)
        self._seed()

    @staticmethod
    def _lock(conn):
        # UPDATE obtains an exclusive row lock in PostgreSQL and a write lock in
        # SQLite. All scheduling writers must acquire this first, then re-read.
        conn.execute(update(guard).where(guard.c.id == 1)
                     .values(revision=guard.c.revision + 1))

    def _seed(self):
        # The guard bootstrap is idempotent even if two processes begin together.
        with self.engine.begin() as conn:
            if self.engine.dialect.name == "postgresql":
                from sqlalchemy.dialects.postgresql import insert as upsert
            else:
                from sqlalchemy.dialects.sqlite import insert as upsert
            conn.execute(upsert(guard).values(id=1, revision=0).on_conflict_do_nothing(
                index_elements=["id"]))
        with self.engine.begin() as conn:
            self._lock(conn)
            if conn.execute(select(technicians.c.id).limit(1)).first() is None:
                conn.execute(insert(technicians), [
                    {"id": 1, "name": "Tech A"}, {"id": 2, "name": "Tech B"},
                    {"id": 3, "name": "Tech C"}])
            if conn.execute(select(customers.c.id).limit(1)).first() is None:
                conn.execute(insert(customers), [
                    {"id": i, "name": f"Mock Customer {i:02d}", "opt_out": False}
                    for i in range(1, 15)])
            if conn.execute(select(visits.c.id).where(visits.c.visit_date == self.day).limit(1)).first():
                return
            for i in range(1, 11):
                vid = conn.execute(insert(visits).values(
                    customer_id=i, visit_date=self.day, status="booked",
                    problem="", landmark="", reason="Original booking").returning(visits.c.id)).scalar_one()
                conn.execute(insert(schedule).values(visit_id=vid, technician_id=(i-1)%3+1,
                    visit_date=self.day, slot=SLOTS[(i-1)//3]))
            for idx, pref in enumerate(SLOTS, 11):
                conn.execute(insert(waitlist).values(customer_id=idx, visit_date=self.day,
                    preferred_slot=pref, problem="Appliance inspection",
                    landmark=f"Mock Landmark {idx}", status="waiting"))

    def close(self):
        self.engine.dispose()
        if self.mongo is not None:
            self.mongo.close()

    def get_visit(self, visit_id: int):
        with self.engine.connect() as conn:
            stmt = select(visits, customers.c.name, customers.c.opt_out,
                          schedule.c.slot, schedule.c.technician_id).select_from(
                visits.join(customers).outerjoin(schedule, visits.c.id == schedule.c.visit_id)
            ).where(visits.c.id == visit_id)
            row = row_dict(conn.execute(stmt).first())
            if row is None:
                raise ValueError("Unknown visit ID")
            return row

    def list_visits(self):
        with self.engine.connect() as conn:
            return [row_dict(r) for r in conn.execute(select(visits.c.id, customers.c.name,
                visits.c.status, schedule.c.slot, customers.c.opt_out).select_from(
                    visits.join(customers).outerjoin(schedule, visits.c.id == schedule.c.visit_id)
                ).where(visits.c.visit_date == self.day).order_by(visits.c.id))]

    def list_schedule(self):
        """Join query equivalent to the assignment's required SQL listing."""
        with self.engine.connect() as conn:
            return [row_dict(r) for r in conn.execute(select(
                schedule.c.visit_id, technicians.c.name.label("technician"),
                schedule.c.technician_id, schedule.c.visit_date, schedule.c.slot,
                customers.c.name.label("customer"), visits.c.status
            ).select_from(schedule.join(technicians).join(visits).join(customers))
             .where(schedule.c.visit_date == self.day)
             .order_by(technicians.c.id, schedule.c.slot))]

    def list_waitlist(self):
        with self.engine.connect() as conn:
            return [row_dict(r) for r in conn.execute(select(waitlist).where(
                waitlist.c.visit_date == self.day).order_by(waitlist.c.id))]

    @staticmethod
    def _free(conn, day, exclude_visit=None):
        stmt = select(schedule.c.technician_id, schedule.c.slot).where(schedule.c.visit_date == day)
        if exclude_visit is not None:
            stmt = stmt.where(schedule.c.visit_id != exclude_visit)
        busy = set(conn.execute(stmt).tuples().all())
        tech_ids = conn.execute(select(technicians.c.id).order_by(technicians.c.id)).scalars().all()
        return [(t, s) for s in SLOTS for t in tech_ids if (t, s) not in busy]

    def _fill_freed(self, conn, day, tech_id, slot, exclude_customer):
        """FIFO within a compatible slot; mock waitlist implies prior consent."""
        candidate = conn.execute(select(waitlist).join(customers).where(
            waitlist.c.visit_date == day, waitlist.c.status == "waiting",
            waitlist.c.preferred_slot == slot, customers.c.opt_out.is_(False),
            waitlist.c.customer_id != exclude_customer,
            ~select(visits.c.id).where(visits.c.customer_id == waitlist.c.customer_id,
                                      visits.c.visit_date == day).exists()
        ).order_by(waitlist.c.id).limit(1)).first()
        if not candidate:
            return None
        w = row_dict(candidate)
        vid = conn.execute(insert(visits).values(
            customer_id=w["customer_id"], visit_date=day, status="confirmed",
            problem=w["problem"], landmark=w["landmark"],
            reason="Pre-authorized FIFO waitlist promotion").returning(visits.c.id)).scalar_one()
        conn.execute(insert(schedule).values(visit_id=vid, technician_id=tech_id,
            visit_date=day, slot=slot))
        conn.execute(update(waitlist).where(waitlist.c.id == w["id"]).values(status="promoted"))
        return {"visit_id": vid, "customer_id": w["customer_id"], "slot": slot,
                "reason": "First compatible pre-authorized waiting customer"}

    def apply_action(self, visit_id: int, action: str, reason: str, *,
                     slot: str | None = None, problem: str = "", landmark: str = "",
                     opt_out: bool = False) -> dict:
        """Mutate only under a transaction; a conflict leaves the previous slot intact."""
        try:
            with self.engine.begin() as conn:
                self._lock(conn)
                v = row_dict(conn.execute(select(visits).where(visits.c.id == visit_id)).first())
                if not v:
                    raise ValueError("Unknown visit")
                person = row_dict(conn.execute(select(customers).where(
                    customers.c.id == v["customer_id"])).first())
                old = row_dict(conn.execute(select(schedule).where(
                    schedule.c.visit_id == visit_id)).first())
                day = v["visit_date"]
                if opt_out or action == "opt_out":
                    conn.execute(update(customers).where(customers.c.id == v["customer_id"])
                                 .values(opt_out=True))
                if (person["opt_out"] or opt_out) and action not in {"opt_out", "urgent"}:
                    action, reason = "opt_out", "Customer opted out; no further automated contact"
                if action in {"invalid_key", "collecting", "faq_answered"}:
                    return {"outcome": action, "reason": reason}
                if v["status"] == "cancelled":
                    return {"outcome": "already_cancelled", "reason": "Visit was previously cancelled"}
                if action == "cancel":
                    conn.execute(delete(schedule).where(schedule.c.visit_id == visit_id))
                    conn.execute(update(visits).where(visits.c.id == visit_id).values(
                        status="cancelled", reason=reason))
                    promoted = self._fill_freed(conn, day, old["technician_id"], old["slot"],
                                               v["customer_id"]) if old else None
                    return {"outcome": "cancelled", "reason": reason, "promoted": promoted}
                if action in {"confirm", "reschedule"}:
                    if slot not in SLOTS or not problem.strip() or not landmark.strip():
                        raise ValueError("Scheduling requires canonical slot, problem and landmark")
                    free = self._free(conn, day, exclude_visit=visit_id)
                    choices = [(t, s) for t, s in free if s == slot]
                    if not choices:
                        conn.execute(update(visits).where(visits.c.id == visit_id).values(
                            status="needs_clarification", reason="Requested slot is full; old reservation retained"))
                        options = list(dict.fromkeys(s for _, s in free))
                        return {"outcome": "slot_conflict", "reason": "Requested time is full; original reservation retained",
                                "alternatives": options}
                    tech_id = old["technician_id"] if old and old["slot"] == slot else choices[0][0]
                    changed = old is not None and (old["technician_id"], old["slot"]) != (tech_id, slot)
                    if old:
                        conn.execute(update(schedule).where(schedule.c.visit_id == visit_id).values(
                            technician_id=tech_id, slot=slot))
                    else:
                        conn.execute(insert(schedule).values(visit_id=visit_id, technician_id=tech_id,
                            visit_date=day, slot=slot))
                    outcome = "rescheduled" if changed else "confirmed"
                    conn.execute(update(visits).where(visits.c.id == visit_id).values(
                        status="confirmed", problem=problem, landmark=landmark, reason=reason))
                    promoted = self._fill_freed(conn, day, old["technician_id"], old["slot"],
                                               v["customer_id"]) if changed else None
                    return {"outcome": outcome, "reason": reason, "technician_id": tech_id,
                            "slot": slot, "promoted": promoted}
                status = {
                    "missed_call": "missed_call", "clarify": "needs_clarification",
                    "human": "human_review", "urgent": "urgent_review", "opt_out": "opt_out",
                }.get(action, "human_review")
                conn.execute(update(visits).where(visits.c.id == visit_id).values(
                    status=status, reason=reason))
                return {"outcome": action, "reason": reason}
        except IntegrityError:
            # Unique constraint is a final backstop; rolled-back transaction cannot
            # lose the old reservation or partially promote a waiting customer.
            return {"outcome": "db_conflict", "reason": "Concurrent reservation conflict; retry or human review"}

    def log_turn(self, visit_id: int, call_id: str, raw_input: str, outcome: str,
                 reason: str, document: dict, event_id: str | None = None):
        eid = event_id or str(uuid4())
        timestamp = datetime.now(IST).isoformat()
        record = {"id": eid, "call_id": call_id, "visit_id": visit_id,
                  "received_at": timestamp, "raw_input": raw_input,
                  "outcome": outcome, "reason": reason}
        with self.engine.begin() as conn:
            if self.engine.dialect.name == "postgresql":
                from sqlalchemy.dialects.postgresql import insert as upsert
            else:
                from sqlalchemy.dialects.sqlite import insert as upsert
            conn.execute(upsert(events).values(**record).on_conflict_do_nothing(index_elements=["id"]))
        doc = {**document, **record, "_id": eid}
        if self.collection is not None:
            self.collection.replace_one({"_id": eid}, doc, upsert=True)
        else:
            with self._json_lock:
                entries = json.loads(self.log_path.read_text(encoding="utf-8")) if self.log_path.exists() else []
                entries = [x for x in entries if x["_id"] != eid] + [doc]
                tmp = self.log_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(self.log_path)

    def call_responses(self, visit_id: int | None = None):
        with self.engine.connect() as conn:
            stmt = select(events).order_by(events.c.received_at)
            if visit_id is not None:
                stmt = stmt.where(events.c.visit_id == visit_id)
            return [row_dict(r) for r in conn.execute(stmt)]

    def documents(self, handoff_only=False):
        filters = {"human_handoff": True} if handoff_only else {}
        if self.collection is not None:
            return list(self.collection.find(filters))
        entries = json.loads(self.log_path.read_text(encoding="utf-8")) if self.log_path.exists() else []
        return [d for d in entries if not handoff_only or d.get("human_handoff") is True]
