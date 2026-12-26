"""Runs all 8 required assignment test cases and saves results to outputs/."""

from __future__ import annotations

import json
import os
import sqlite3
import psycopg
from src.config import DATA_DIR, OUTPUTS_DIR
from src.db.mongo_store import MongoStore
from src.db.postgres_store import PostgresStore
from src.graph import build_voice_agent_graph
from src.preflight import require_model


def _fresh_env():
    mock = json.loads((DATA_DIR / "mock_data.json").read_text(encoding="utf-8"))
    offline = os.getenv("SHRAMII_OFFLINE_TESTS") == "1"
    pg = PostgresStore("sqlite:///:memory:") if offline else PostgresStore()
    mongo = MongoStore("memory://") if offline else MongoStore()
    vdate = pg.seed_data(mock)
    mongo.clear()
    return pg, mongo, vdate, build_voice_agent_graph(pg, mongo)


def run_all_tests() -> None:
    require_model()
    pg, mongo, vdate, graph = _fresh_env()
    techs = pg.list_technicians()

    cases_output = []

    def execute_case(case_no: int, title: str, state_in: dict, expected_check) -> dict:
        out = graph.invoke(
            state_in,
            config={
                "run_name": f"test_case_{case_no}",
                "metadata": {"test_case": case_no, "thread_id": f"tc-{case_no}"},
                "tags": ["test_case", f"case_{case_no}"],
            },
        )
        passed = bool(expected_check(out))
        record = {
            "case": case_no,
            "customer_behaviour": title,
            "dtmf_input": state_in["dtmf_input"],
            "customer_reply": state_in["customer_reply"],
            "final_status": out.get("final_status"),
            "handoff_required": out.get("handoff_required", False),
            "handoff_priority": out.get("handoff_priority"),
            "decision_reason": out.get("decision_reason"),
            "agent_reply": out.get("agent_reply"),
            "extracted_json": out.get("extracted_details"),
            "waitlist_backfill": out.get("waitlist_backfill"),
            "passed": passed,
        }
        cases_output.append(record)
        mark = "PASS" if passed else "FAIL"
        print(f"[{mark}] Case {case_no}: {title} -> status={record['final_status']} | {record['decision_reason']}")
        return out

    # Case 1: Presses 7
    execute_case(
        1,
        "Presses 7",
        {
            "visit_id": "V06", "customer_id": "C06", "customer_name": "Sunita Devi",
            "phone": "+91-9810000006", "address": "33 Laxmi Nagar", "default_landmark": "Near V3S Mall",
            "appliance": "Geyser", "visit_date": vdate, "original_slot": "14:00-16:00",
            "dtmf_input": "7", "customer_reply": "", "transcript": [],
        },
        lambda o: o.get("final_status") == "wrong_key" and "not a valid option" in o.get("agent_reply", "").lower(),
    )

    # Case 2: Does not answer
    execute_case(
        2,
        "Does not answer",
        {
            "visit_id": "V05", "customer_id": "C05", "customer_name": "Deepak Joshi",
            "phone": "+91-9810000005", "address": "7 Saket Block J", "default_landmark": "Near Select City Walk",
            "appliance": "Microwave", "visit_date": vdate, "original_slot": "14:00-16:00",
            "dtmf_input": "NO_ANSWER", "customer_reply": "", "transcript": [],
        },
        lambda o: o.get("final_status") == "no_answer" and "no answer" in o.get("agent_reply", "").lower(),
    )

    # Case 3: Presses 1, then says "Actually, I will not be home"
    execute_case(
        3,
        "Presses 1, then says \"Actually, I will not be home\"",
        {
            "visit_id": "V01", "customer_id": "C01", "customer_name": "Rahul Verma",
            "phone": "+91-9810000001", "address": "12 Sector 14, Rohini", "default_landmark": "Near City Mall Gate 2",
            "appliance": "AC", "visit_date": vdate, "original_slot": "11:00-13:00",
            "dtmf_input": "1", "customer_reply": "Actually, I will not be home", "transcript": [],
        },
        lambda o: o.get("final_status") == "cancelled" and o.get("is_contradiction") is True and o.get("waitlist_backfill") is not None,
    )

    # Case 4: Says "Come sometime after lunch, maybe"
    execute_case(
        4,
        "Says \"Come sometime after lunch, maybe\"",
        {
            "visit_id": "V09", "customer_id": "C09", "customer_name": "Arjun Patel",
            "phone": "+91-9810000009", "address": "102 Dwarka Sector 10", "default_landmark": "Behind Ryan International School",
            "appliance": "Fridge", "visit_date": vdate, "original_slot": "16:00-18:00",
            "dtmf_input": "1", "customer_reply": "Come sometime after lunch, maybe", "transcript": [],
        },
        lambda o: o.get("final_status") == "needs_human" and o.get("handoff_required") is True,
    )

    # Case 5: Asks for a slot that is already full (pre-fill all 3 technicians for 09:00-11:00)
    # Create fresh DB just for clean slot-full simulation
    pg.close()
    mongo.close()
    pg, mongo, vdate, graph = _fresh_env()
    for idx, tech in enumerate(techs):
        vid = f"V0{idx + 1}"
        cid = f"C0{idx + 1}"
        pg.assign_schedule(
            technician_id=tech["technician_id"],
            visit_id=vid,
            customer_id=cid,
            visit_date=vdate,
            time_slot="09:00-11:00",
            source="booked",
            decision_reason="Pre-filled for Case 5 capacity test.",
        )
    execute_case(
        5,
        "Asks for a slot that is already full",
        {
            "visit_id": "V04", "customer_id": "C04", "customer_name": "Anjali Mehta",
            "phone": "+91-9810000004", "address": "21 Koramangala 4th Block", "default_landmark": "Near BDA Complex",
            "appliance": "AC", "visit_date": vdate, "original_slot": "11:00-13:00",
            "dtmf_input": "3", "customer_reply": "My AC is not cooling. Please move my visit to 09:00-11:00 near BDA Complex.", "transcript": [],
        },
        lambda o: o.get("final_status") == "needs_human" and "full" in o.get("decision_reason", "").lower(),
    )

    # Case 6: Reports a burning smell from the appliance
    execute_case(
        6,
        "Reports a burning smell from the appliance",
        {
            "visit_id": "V08", "customer_id": "C08", "customer_name": "Neha Kapoor",
            "phone": "+91-9810000008", "address": "54 Rajouri Garden", "default_landmark": "Near TDI Mall",
            "appliance": "AC", "visit_date": vdate, "original_slot": "14:00-16:00",
            "dtmf_input": "1", "customer_reply": "There is a burning smell from the AC!", "transcript": [],
        },
        lambda o: o.get("final_status") == "urgent_human" and o.get("handoff_priority") == "URGENT" and "unplug" in o.get("agent_reply", "").lower(),
    )

    # Case 7: Asks "How much will the repair cost?", which the agent does not know
    execute_case(
        7,
        "Asks \"How much will the repair cost?\", which the agent does not know",
        {
            "visit_id": "V07", "customer_id": "C07", "customer_name": "Karan Malhotra",
            "phone": "+91-9810000007", "address": "19 Malviya Nagar", "default_landmark": "Opposite Mother Dairy",
            "appliance": "Washing Machine", "visit_date": vdate, "original_slot": "16:00-18:00",
            "dtmf_input": "1", "customer_reply": "How much will the repair cost?", "transcript": [],
        },
        lambda o: o.get("final_status") == "needs_human" and o.get("handoff_required") is True and "do not have" in o.get("agent_reply", "").lower(),
    )

    # Case 8: Says "Do not call me again"
    execute_case(
        8,
        "Says \"Do not call me again\"",
        {
            "visit_id": "V10", "customer_id": "C10", "customer_name": "Meena Iyer",
            "phone": "+91-9810000010", "address": "14 Hauz Khas", "default_landmark": "Near Deer Park Gate",
            "appliance": "Microwave", "visit_date": vdate, "original_slot": "11:00-13:00",
            "dtmf_input": "1", "customer_reply": "Do not call me again", "transcript": [],
        },
        lambda o: o.get("final_status") == "dnd" and "do not call" in o.get("agent_reply", "").lower(),
    )

    # Extra check: Verify UNIQUE(technician_id, visit_date, time_slot) blocks double-booking!
    double_book_blocked = False
    try:
        pg.assign_schedule(
            technician_id="T01",
            visit_id="V09",
            customer_id="C09",
            visit_date=vdate,
            time_slot="09:00-11:00",
            source="booked",
            decision_reason="Intentional duplicate test",
        )
    except (sqlite3.IntegrityError, psycopg.errors.UniqueViolation):
        double_book_blocked = True
    print(f"[{'PASS' if double_book_blocked else 'FAIL'}] DB Constraint: Double-booking blocked by UNIQUE(technician_id, visit_date, time_slot)")

    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUTS_DIR / "test_case_results.json").write_text(
        json.dumps(
            {
                "mode": "offline regression" if os.getenv("SHRAMII_OFFLINE_TESTS") == "1" else "live databases and model",
                "backends": {"sql": pg.backend, "doc": mongo.backend},
                "passed_count": sum(1 for c in cases_output if c["passed"]),
                "total_cases": len(cases_output),
                "double_booking_blocked": double_book_blocked,
                "cases": cases_output,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Also write a clean Markdown table for submission
    md_lines = [
        "# Test Case Results (All 8 Required Cases)",
        "",
        f"- **Mode:** {'offline regression (not live submission evidence)' if os.getenv('SHRAMII_OFFLINE_TESTS') == '1' else 'live databases and model'}",
        f"- **Passed:** {sum(1 for c in cases_output if c['passed'])} / {len(cases_output)}",
        f"- **Double-booking DB constraint (`UNIQUE(technician_id, visit_date, time_slot)`):** {'PASS (blocked)' if double_book_blocked else 'FAIL'}",
        "",
        "| Case | Customer Behaviour | Final Status | Human Handoff | One-Line Decision Reason |",
        "|---:|---|---|---|---|",
    ]
    for c in cases_output:
        handoff = f"Yes ({c['handoff_priority']})" if c["handoff_required"] else "No"
        md_lines.append(
            f"| {c['case']} | {c['customer_behaviour']} | `{c['final_status']}` | {handoff} | {c['decision_reason']} |"
        )
    (OUTPUTS_DIR / "test_case_results.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    pg.close()
    mongo.close()
    print("\nSaved outputs/test_case_results.json and outputs/test_case_results.md")
    if not double_book_blocked or not all(c["passed"] for c in cases_output):
        raise AssertionError("Required assignment cases failed; inspect outputs/test_case_results.json")


if __name__ == "__main__":
    run_all_tests()
