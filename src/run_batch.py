"""Batch runner: processes all 10 visits for tomorrow and prints DB demo queries."""

from __future__ import annotations

import json
from src.config import DATA_DIR, OUTPUTS_DIR, active_llm_provider
from src.db.mongo_store import MongoStore
from src.db.postgres_store import PostgresStore, tomorrow_iso
from src.graph import build_voice_agent_graph
from src.preflight import require_model


def run_batch() -> None:
    require_model()
    mock = json.loads((DATA_DIR / "mock_data.json").read_text(encoding="utf-8"))
    visit_meta = {v["visit_id"]: v for v in mock["visits"]}

    pg = PostgresStore()
    mongo = MongoStore()
    vdate = tomorrow_iso()
    if not pg.list_visits(vdate):
        raise RuntimeError("Seed tomorrow's mock visits first: python -m src.seed")

    graph = build_voice_agent_graph(pg, mongo)

    print("=" * 72)
    print(f"SHRAMII VOICE AI AGENT — BATCH RUN ({vdate})")
    print(f"LLM Mode: {active_llm_provider()} | SQL: {pg.backend} | DocDB: {mongo.backend}")
    print("=" * 72)

    results = []
    for visit in pg.list_visits(vdate):
        if visit["visit_id"] not in visit_meta:
            continue
        sim = visit_meta[visit["visit_id"]]
        state_in = {
            "visit_id": visit["visit_id"],
            "customer_id": visit["customer_id"],
            "customer_name": visit["customer_name"],
            "phone": visit["phone"],
            "address": visit["address"],
            "default_landmark": visit["landmark"] or "",
            "appliance": visit["appliance"],
            "visit_date": vdate,
            "original_slot": visit["original_slot"],
            "dtmf_input": sim["sim_dtmf"],
            "customer_reply": sim["sim_reply"],
            "transcript": [],
        }
        out = graph.invoke(
            state_in,
            config={
                "run_name": f"visit_{visit['visit_id']}",
                "metadata": {"visit_id": visit["visit_id"], "thread_id": visit["visit_id"]},
                "tags": ["batch_run", sim["sim_dtmf"]],
            },
        )
        results.append(out)
        print(
            f"[{visit['visit_id']}] {visit['customer_name']:15s} | DTMF={sim['sim_dtmf']:9s} "
            f"-> {out['final_status']:12s} | {out['decision_reason']}"
        )

    print("\n" + "-" * 72)
    print("POSTGRESQL DEMO QUERY: Tomorrow's Final Schedule by Technician")
    print("-" * 72)
    schedule = pg.get_tomorrow_schedule_by_technician(vdate)
    for row in schedule:
        print(
            f"  {row['technician_name']:13s} | {row['time_slot']} | {row['visit_id']:6s} | "
            f"{row['customer_name']:15s} | {row['appliance']:15s} | {row['source']:8s} | {row['decision_reason']}"
        )

    print("\n" + "-" * 72)
    print("MONGODB DEMO QUERY: Cases Sent to Human (handoff_required = True)")
    print("-" * 72)
    handoffs = mongo.find_human_handoffs()
    for doc in handoffs:
        print(
            f"  {doc['visit_id']} | {doc['customer_name']:15s} | priority={doc['handoff_priority']:6s} "
            f"| reason={doc['handoff_reason']}"
        )

    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    summary = {
        "visit_date": vdate,
        "model_mode": active_llm_provider(),
        "backends": {"sql": pg.backend, "doc": mongo.backend},
        "total_visits": len(results),
        "schedule_by_technician": schedule,
        "human_handoffs_count": len(handoffs),
        "sample_mongo_document": handoffs[0] if handoffs else None,
    }
    (OUTPUTS_DIR / "batch_run_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nSaved batch summary to outputs/batch_run_summary.json")

    pg.close()
    mongo.close()


if __name__ == "__main__":
    run_batch()
