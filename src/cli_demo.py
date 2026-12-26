"""Interactive CLI text simulation — great for recording your 3-minute demo video."""

from __future__ import annotations

import json
from src.config import DATA_DIR
from src.db.mongo_store import MongoStore
from src.db.postgres_store import PostgresStore, tomorrow_iso
from src.graph import PROMPT_MENU, build_voice_agent_graph
from src.preflight import require_model


def main() -> None:
    require_model()
    mock = json.loads((DATA_DIR / "mock_data.json").read_text(encoding="utf-8"))
    pg = PostgresStore()
    mongo = MongoStore()
    vdate = tomorrow_iso()
    if not any(v["visit_id"] == "V01" for v in pg.list_visits(vdate)):
        raise RuntimeError("Seed tomorrow's mock visits first: python -m src.seed")
    if pg.customer_is_dnd("C01"):
        print("Outreach skipped: customer is on the Do Not Call list.")
        pg.close()
        mongo.close()
        return
    graph = build_voice_agent_graph(pg, mongo)

    print("=== Shramii Voice AI Agent (Interactive Text Simulator) ===")
    print(f"Agent: Hello Rahul! This is Shramii regarding your AC repair tomorrow ({vdate}, 09:00-11:00).")
    print(f"Agent: {PROMPT_MENU}")
    dtmf = input("Your key press (1 / 2 / 3 / 7 / ENTER for no answer): ").strip()
    reply = ""
    if dtmf in ("1", "3"):
        print("Agent: Please tell us the appliance problem, nearby landmark, and preferred time slot (Hindi or English):")
        reply = input("Your reply: ").strip()

    out = graph.invoke(
        {
            "visit_id": "V01",
            "customer_id": "C01",
            "customer_name": "Rahul Verma",
            "phone": "+91-9810000001",
            "address": "12 Sector 14, Rohini",
            "default_landmark": "Near City Mall Gate 2",
            "appliance": "AC",
            "visit_date": vdate,
            "original_slot": "09:00-11:00",
            "dtmf_input": dtmf or "NO_ANSWER",
            "customer_reply": reply,
            "transcript": [],
        }
    )

    print("\n--- Result ---")
    print(f"Agent Reply : {out.get('agent_reply')}")
    print(f"Final Status: {out.get('final_status')}")
    print(f"Reason      : {out.get('decision_reason')}")
    if out.get("extracted_details"):
        print("Extracted JSON:")
        print(json.dumps(out["extracted_details"], indent=2, ensure_ascii=False))
    if out.get("waitlist_backfill"):
        print(f"Waitlist Backfill: {out['waitlist_backfill']['reason']}")

    pg.close()
    mongo.close()


if __name__ == "__main__":
    main()
