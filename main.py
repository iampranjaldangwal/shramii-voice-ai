"""Interactive text simulation. No real phone calls or customer data are used."""
from __future__ import annotations

import argparse
import json

from dotenv import load_dotenv
load_dotenv()

from agents.graph import VoiceAgent
from database.db_manager import DBManager

def show_schedule(db):
    print(f"\nTomorrow's schedule ({db.day.isoformat()} IST):")
    print(f"{'Technician':<12} {'Window':<13} {'Visit':<7} {'Customer':<19} Status")
    print("-" * 75)
    for r in db.list_schedule():
        print(f"{r['technician']:<12} {r['slot']:<13} {r['visit_id']:<7} {r['customer']:<19} {r['status']}")
    print("\nWaiting list:")
    for r in db.list_waitlist():
        print(f"  Customer {r['customer_id']:02d}: {r['preferred_slot']} — {r['status']}")

def simulate(agent, visit_id):
    state = agent.start(visit_id)
    print(f"\nAgent: {state['reply']}")
    while not state.get("terminal"):
        try:
            text = input("Customer (blank=[NO_ANSWER], /exit=leave simulator): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nSimulator closed without cancelling the visit.")
            return
        if text == "/exit":
            print("Simulator closed; no cancellation inferred.")
            return
        try:
            state = agent.turn(state, text)
        except Exception as exc:
            print(f"Turn failed ({type(exc).__name__}). Review the database/logs before retrying.")
            return
        print(f"Agent: {state['reply']}")
        print(f"  [{state['outcome']}] {state['reason']}")
        if state.get("extracted"):
            print("  Extracted:", json.dumps(state["extracted"], ensure_ascii=False))
        if state.get("rag"):
            print("  RAG:", json.dumps(state["rag"], ensure_ascii=False))
        if state.get("decision", {}).get("promoted"):
            print("  Waitlist auto-fill:", json.dumps(state["decision"]["promoted"], ensure_ascii=False))
    print("Call ended. Human handoff:", state.get("human_handoff", False))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--mock", action="store_true", help="Force SQLite and JSON")
    modes.add_argument("--live", action="store_true", help="Try PostgreSQL and MongoDB")
    parser.add_argument("--offline", action="store_true", help="Avoid calling Groq")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--visit", type=int, help="Start a particular visit")
    actions.add_argument("--schedule", action="store_true", help="Print schedule and waiting list")
    actions.add_argument("--handoffs", action="store_true", help="Print saved human handoff documents")
    actions.add_argument("--logs", action="store_true", help="Print SQL call response audit")
    args = parser.parse_args()
    db = DBManager(use_mock=True if args.mock else (False if args.live else None))
    try:
        print(f"Storage: {db.mode} | Tomorrow: {db.day.isoformat()} | Mock customer data only")
        if args.schedule:
            show_schedule(db)
            return
        if args.handoffs or args.logs:
            print(json.dumps(db.documents(handoff_only=True) if args.handoffs else db.call_responses(),
                             indent=2, ensure_ascii=False, default=str))
            return
        agent = VoiceAgent(db, use_llm=False if args.offline else None)
        print(f"Embeddings: {agent.kb.mode} | Groq configured: {agent.extractor.chain is not None}")
        if args.visit is not None:
            simulate(agent, args.visit)
            show_schedule(db)
            return
        while True:
            print("\nVisits:")
            for v in db.list_visits():
                print(f"  {v['id']:>2}: {v['name']} | {v['slot'] or 'no slot'} | {v['status']}"
                      + (" | DO NOT CALL" if v["opt_out"] else ""))
            print("Commands: visit ID, schedule, handoffs, logs, quit")
            try:
                command = input("> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                break
            if command in {"q", "quit", "exit"}:
                break
            if command == "schedule":
                show_schedule(db)
            elif command == "handoffs":
                print(json.dumps(db.documents(handoff_only=True), indent=2, ensure_ascii=False, default=str))
            elif command == "logs":
                print(json.dumps(db.call_responses(), indent=2, ensure_ascii=False, default=str))
            elif command.isdigit():
                try:
                    simulate(agent, int(command))
                except ValueError as exc:
                    print(exc)
            else:
                print("Select an existing visit ID or command.")
    finally:
        db.close()

if __name__ == "__main__":
    main()
