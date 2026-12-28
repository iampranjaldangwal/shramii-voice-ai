"""Execute 8 required acceptance scenarios and 6 additional safeguards.

Default: isolated SQLite + JSON, deterministic extraction and FAISS.
--trace: additionally emit one success trace and one controlled failed trace
         to the configured LangSmith project, with no fabricated trace links.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
load_dotenv()

from langsmith import traceable, tracing_context, get_current_run_tree
from langchain_core.tracers.langchain import wait_for_all_tracers
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from agents.graph import VoiceAgent
from database.db_manager import DBManager, schedule, visits, IST
from rag.knowledge_base import KnowledgeBase

DETAILS = "problem: AC not cooling; landmark: Clock Tower; slot: "
ROOT = Path(__file__).resolve().parent

def require(condition, message):
    if not condition:
        raise AssertionError(message)

def conversation(agent, visit_id, *turns):
    state = agent.start(visit_id)
    for t in turns:
        state = agent.turn(state, t)
    return state

def assert_no_duplicates(db):
    rows = db.list_schedule()
    keys = [(r["technician_id"], r["visit_date"], r["slot"]) for r in rows]
    require(len(keys) == len(set(keys)), "Duplicate technician/date/slot")

def case1(a, db):
    s = conversation(a, 1, "7")
    require(s["outcome"] == "invalid_key" and not s["terminal"], "Expected retry")
    require("Invalid input" in s["reply"], "Missing retry prompt")
    require(db.call_responses(1)[-1]["raw_input"] == "7", "Missing wrong-key audit")
    require(db.get_visit(1)["status"] == "booked", "Invalid key must not cancel")
    return s

def case2(a, db):
    s = conversation(a, 1, "[NO_ANSWER]")
    require(s["outcome"] == "missed_call" and s["terminal"], "Expected missed call")
    require(db.get_visit(1)["status"] == "missed_call", "Missing relational missed status")
    require(db.get_visit(1)["slot"] == "09:00-11:00", "Missed call must retain reservation")
    return s

def case3(a, db):
    s = conversation(a, 1, "1", "Actually, I will not be home")
    require(s["outcome"] == "clarify" and not s["terminal"], "Expected clarification")
    require(db.get_visit(1)["status"] == "needs_clarification", "Confirmation not overridden")
    require(s["requested_action"] == "", "Pending confirm not cleared")
    require(db.get_visit(1)["slot"] == "09:00-11:00", "Old reservation lost")
    return s

def case4(a, db):
    s = conversation(a, 1, "1", "Come sometime after lunch, maybe")
    require(s["outcome"] == "clarify" and "exact" in s["reply"], "Expected exact-window question")
    require(not s["details"].get("preferred_slot"), "Vague slot was inferred")
    s = a.turn(s, "maybe after lunch")
    require(s["human_handoff"] and s["terminal"], "Repeated ambiguity must escalate")
    return s

def case5(a, db):
    before = db.get_visit(1)
    s = conversation(a, 1, "3", DETAILS + "11:00-13:00")
    require(s["outcome"] == "slot_conflict", "Full window must not book")
    require("16:00-18:00" in s["decision"]["alternatives"], "Missing alternative")
    require(db.get_visit(1)["slot"] == before["slot"], "Previous booking lost")
    require(len(db.list_schedule()) == 10, "Conflict changed schedule")
    assert_no_duplicates(db)
    return s

def case6(a, db):
    s = conversation(a, 1, "1", "There is a burning smell from the appliance")
    require(s["outcome"] == "urgent" and s["human_handoff"] and s["terminal"],
            "No immediate urgent handoff")
    require("stop using" in s["reply"].lower(), "Missing safety warning")
    require(db.get_visit(1)["status"] == "urgent_review", "Urgent case not recorded")
    require(bool(db.documents(handoff_only=True)), "Urgent document not persisted")
    return s

def case7(a, db):
    s = conversation(a, 1, "1", "How much will the repair cost?")
    require(s["outcome"] == "human" and s["human_handoff"], "Unknown price should hand off")
    require(s["rag"]["known"] is False and not s["rag"]["sources"], "Fabricated price")
    require(bool(s["rag"]["retrieved"]), "No vector retrieval evidence")
    require(bool(db.documents(handoff_only=True)), "Handoff missing from document store")
    return s

def case8(a, db):
    s = conversation(a, 1, "1", "Do not call me again")
    require(s["outcome"] == "opt_out" and s["terminal"], "Opt-out didn't terminate")
    require(db.get_visit(1)["opt_out"] is True, "Preference not saved")
    require(a.start(1)["terminal"] is True, "Future automated calls not blocked")
    try:
        a.turn(s, "1")
    except ValueError:
        pass
    else:
        raise AssertionError("Terminal state accepted new input")
    require(db.get_visit(1)["slot"] is not None, "Opt-out incorrectly cancelled booking")
    return s

def case9(a, db):
    s = conversation(a, 1, "1", DETAILS + "09:00-11:00")
    require(s["outcome"] == "confirmed" and s["terminal"], "Confirmation failed")
    require(db.get_visit(1)["problem"] == "AC not cooling", "Problem not stored")
    require(db.get_visit(1)["landmark"] == "Clock Tower", "Landmark not stored")
    require(len(db.documents()) == 2, "Missing turn transcripts")
    return s

def case10(a, db):
    s = conversation(a, 1, "2")
    require(s["outcome"] == "cancelled", "Cancellation failed")
    require(s["decision"]["promoted"]["customer_id"] == 11, "Compatible FIFO not promoted")
    require(db.get_visit(1)["slot"] is None, "Cancellation left reservation")
    require(len(db.list_schedule()) == 10, "Freed slot not filled")
    require(db.list_waitlist()[0]["status"] == "promoted", "Waitlist record not updated")
    return s

def case11(a, db):
    s = conversation(a, 1, "3", "समस्या: फ्रिज ठंडा नहीं हो रहा; पता: घंटाघर; समय: 16:00-18:00")
    require(s["outcome"] == "rescheduled", "Hindi/Hinglish reschedule failed")
    require(db.get_visit(1)["landmark"] == "घंटाघर", "Hindi landmark lost")
    require(s["decision"]["promoted"]["customer_id"] == 11, "Previous slot not filled")
    return s

def case12(a, db):
    s = conversation(a, 1, "What is the inspection fee?")
    require(s["outcome"] == "faq_answered" and not s["terminal"], "Known FAQ not answered")
    require(s["rag"]["sources"] == ["inspection"] and "299" in s["reply"], "Wrong grounding")
    return s

def case13(a, db):
    # A direct competing insert must also fail at the database constraint.
    try:
        with db.engine.begin() as conn:
            # Distinct visit/customer ID: specifically trigger the composite
            # technician/date/slot constraint, not the visit_id primary key.
            new_id = conn.execute(insert(visits).values(customer_id=11, visit_date=db.day,
                status="booked", problem="Test", landmark="Test", reason="Test")
                .returning(visits.c.id)).scalar_one()
            conn.execute(insert(schedule).values(visit_id=new_id, technician_id=1,
                                                visit_date=db.day, slot="09:00-11:00"))
    except IntegrityError as exc:
        require("final_schedule.technician_id" in str(exc.orig) and
                "final_schedule.visit_date" in str(exc.orig) and
                "final_schedule.slot" in str(exc.orig), "Unexpected constraint violation")
    else:
        raise AssertionError("Database accepted duplicate reservation")
    assert_no_duplicates(db)
    return {"outcome": "constraint_enforced", "reason": "Unique reservation constraint rejected duplicate",
            "reply": "Database constraint rejected the conflicting write", "decision": {}}

def case14(a, db):
    # Only one remaining free place in 16:00-18:00 after this move.
    first = db.apply_action(2, "reschedule", "Test setup", slot="16:00-18:00",
                            problem="AC", landmark="Mock landmark")
    require(first["outcome"] == "rescheduled", "Setup move failed")
    def move(vid):
        return db.apply_action(vid, "reschedule", "Concurrent test", slot="16:00-18:00",
                               problem="Fridge", landmark="Mock landmark")
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(move, [3, 4]))
    codes = sorted(x["outcome"] for x in outcomes)
    require(codes == ["rescheduled", "slot_conflict"], f"Unexpected concurrent results: {codes}")
    assert_no_duplicates(db)
    return {"outcome": "race_protected", "reason": "Serialized writes and unique slot constraint",
            "reply": "Exactly one writer acquired the final free slot", "decision": {"results": outcomes}}

CASES: list[tuple[str, Callable]] = [
    ("01 — Invalid key 7", case1), ("02 — No answer", case2),
    ("03 — Confirmation contradicted", case3), ("04 — Vague time", case4),
    ("05 — Full requested time", case5), ("06 — Burning smell", case6),
    ("07 — Unknown repair cost", case7), ("08 — Do not call again", case8),
    ("09 — Normal confirmation", case9), ("10 — Cancellation and FIFO waitlist", case10),
    ("11 — Hindi reschedule and waitlist promotion", case11), ("12 — Known FAQ", case12),
    ("13 — Database constraint", case13), ("14 — Concurrent booking race", case14),
]

def run():
    results = []
    kb = KnowledgeBase(mode="hash")
    with tracing_context(enabled=False):
        for name, fn in CASES:
            with tempfile.TemporaryDirectory(prefix="shramii-test-") as tmp:
                db = DBManager(use_mock=True, data_dir=tmp)
                try:
                    require(len(db.list_visits()) == 10 and len(db.list_waitlist()) == 4,
                            "Incorrect seed data")
                    agent = VoiceAgent(db, kb=kb, use_llm=False)
                    s = fn(agent, db)
                    assert_no_duplicates(db)
                    result = {"name": name, "passed": True, "outcome": s["outcome"],
                              "reason": s["reason"], "reply": s["reply"],
                              "details": s.get("details", {}), "decision": s.get("decision", {}),
                              "rag": s.get("rag", {}), "handoff": s.get("human_handoff", False),
                              "sql_events": len(db.call_responses()), "documents": len(db.documents())}
                except Exception as exc:
                    result = {"name": name, "passed": False, "error": f"{type(exc).__name__}: {exc}"}
                finally:
                    db.close()
                results.append(result)
                print(("PASS" if result["passed"] else "FAIL"), name,
                      "—", result.get("outcome", result.get("error")))
    return results

class HandoffRequired(RuntimeError):
    """Intentional business failure for the trace demonstration, not a crash in app."""

def trace_examples():
    if not (os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY")):
        print("Trace demo skipped: configure a LangSmith API key first.")
        return False
    # The context enables tracing explicitly even if the env flag was false.
    # All events contain synthetic data only.
    captured = []
    @traceable(name="Shramii successful repair confirmation", run_type="chain")
    def success():
        tree = get_current_run_tree()
        if tree:
            captured.append(("success", str(tree.id)))
        with tempfile.TemporaryDirectory(prefix="shramii-trace-") as tmp:
            db = DBManager(True, tmp)
            try:
                agent = VoiceAgent(db, use_llm=True)
                s = conversation(agent, 1, "1", DETAILS + "09:00-11:00")
                require(s["outcome"] == "confirmed", "Confirmation failed")
                return {"outcome": s["outcome"], "decision": s["decision"]}
            finally:
                db.close()
    @traceable(name="Shramii failed autonomous quote (intentional handoff)", run_type="chain")
    def failure():
        tree = get_current_run_tree()
        if tree:
            captured.append(("failed_handoff", str(tree.id)))
        with tempfile.TemporaryDirectory(prefix="shramii-trace-") as tmp:
            db = DBManager(True, tmp)
            try:
                agent = VoiceAgent(db, use_llm=True)
                s = conversation(agent, 1, "1", "How much will the repair cost?")
                require(s["human_handoff"] and not s["rag"]["known"], "Missing safe handoff")
                # The application succeeded at safety routing. This controlled
                # outer exception makes autonomous-resolution failure explicit.
                raise HandoffRequired("Unknown repair quote: autonomous resolution rejected; human handoff recorded")
            finally:
                db.close()
    from langsmith import Client
    client = Client()
    project = os.getenv("LANGSMITH_PROJECT") or os.getenv("LANGCHAIN_PROJECT", "default")
    with tracing_context(enabled=True, client=client, project_name=project):
        success()
        try:
            failure()
        except HandoffRequired as exc:
            print(f"Expected traced business failure: {exc}")
    wait_for_all_tracers()
    client.flush()
    print("Trace run IDs and verified URLs:")
    verified = 0
    for label, run_id in captured:
        print(f"  {label}: {run_id}")
        # The ingestion API may be eventually consistent. Never claim a URL
        # was verified simply because a local run ID was allocated.
        for attempt in range(4):
            try:
                run = client.read_run(run_id)
                print(f"    {client.get_run_url(run=run, project_name=project)}")
                verified += 1
                break
            except Exception as exc:
                if attempt == 3:
                    print(f"    Not verified ({type(exc).__name__}); check project manually.")
                else:
                    time.sleep(2)
    print("Project:", project)
    return verified == 2

def write_report(results):
    passed = sum(r["passed"] for r in results)
    mandatory = sum(r["passed"] for r in results[:8])
    report = ["# Automated test results", "",
              f"Generated: {datetime.now(IST).isoformat()}",
              "", "**Mode:** isolated SQLite + JSON; FAISS hashing; deterministic extraction. "
              "No live API, real phone calls, PostgreSQL or MongoDB are claimed tested by this report.",
              "", f"**Mandatory:** {mandatory}/8 passed. **Overall:** {passed}/{len(results)} passed.", "",
              "| Case | Result | Outcome |", "|---|---|---|"]
    for r in results:
        report.append(f"| {r['name']} | {'PASS' if r['passed'] else 'FAIL'} | "
                      f"{r.get('outcome', r.get('error', '')).replace('|', '/')} |")
    for r in results:
        report.extend(["", f"## {r['name']}", "", ' ```json'.lstrip(),
                       json.dumps(r, ensure_ascii=False, indent=2, default=str), "```"])
    (ROOT / "test_results.md").write_text("\n".join(report) + "\n", encoding="utf-8")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="Also attempt the real LangSmith trace pair")
    args = parser.parse_args()
    results = run()
    write_report(results)
    print(f"Results: {sum(r['passed'] for r in results)}/{len(results)} passed; test_results.md")
    if not all(r["passed"] for r in results):
        raise SystemExit(1)
    if args.trace and not trace_examples():
        raise SystemExit(2)

if __name__ == "__main__":
    main()
