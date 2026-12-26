"""Publish and verify one successful and one deliberately failed mock-data trace."""
import json
import os
import time
from datetime import datetime, timezone
from langsmith import Client, trace, tracing_context
from langsmith.utils import LangSmithNotFoundError
from src.config import LANGSMITH_API_KEY, LANGSMITH_ENDPOINT, LANGSMITH_PROJECT, OUTPUTS_DIR
from src.db.mongo_store import MongoStore
from src.db.postgres_store import PostgresStore, tomorrow_iso
from src.graph import build_voice_agent_graph
from src.preflight import require_model


def run_langsmith_demo() -> None:
    require_model()
    if os.getenv("SHRAMII_OFFLINE_TESTS") == "1" or not LANGSMITH_API_KEY:
        raise RuntimeError("Configure LANGSMITH_API_KEY and a model key; live traces cannot be simulated locally.")
    pg, mongo = PostgresStore(), MongoStore()
    client = Client(api_key=LANGSMITH_API_KEY, api_url=LANGSMITH_ENDPOINT)
    summary = {"generated_at": datetime.now(timezone.utc).isoformat(),
               "langsmith_project": LANGSMITH_PROJECT, "langsmith_uploaded": False}
    try:
        day = tomorrow_iso()
        if not any(v["visit_id"] == "V03" for v in pg.list_visits(day)):
            raise RuntimeError("Seed tomorrow's mock visits first: python -m src.seed")
        graph = build_voice_agent_graph(pg, mongo)
        state = dict(visit_id="V03", customer_id="C03", customer_name="Vikram Singh",
                     appliance="Fridge", visit_date=day, original_slot="11:00-13:00",
                     default_landmark="Behind Shiv Mandir", dtmf_input="1", transcript=[],
                     customer_reply="Fridge is not cooling, behind Shiv Mandir, 11:00-13:00 please.")
        with tracing_context(enabled=True, client=client, project_name=LANGSMITH_PROJECT):
            with trace("shramii_successful_trace", inputs=state, client=client) as success:
                result = graph.invoke(state)
                if result.get("final_status") != "confirmed":
                    raise RuntimeError("Success demo did not confirm the visit; inspect its trace before sharing.")
                success.end(outputs=result)
            try:
                with trace("shramii_failed_trace", inputs={"simulate_failure": True}, client=client) as failed:
                    graph.invoke({**state, "simulate_failure": True})
            except RuntimeError as exc:
                if "Simulated telephony gateway timeout" not in str(exc):
                    raise
            else:
                raise AssertionError("Expected the intentional failed trace")
        client.flush()
        for label, run in (("successful_trace", success), ("failed_trace", failed)):
            saved = None
            for attempt in range(10):
                try:
                    saved = client.read_run(run.id)
                    break
                except LangSmithNotFoundError:
                    time.sleep(2)
            if saved is None:
                raise RuntimeError(f"Timed out waiting for LangSmith to index {label} ({run.id}).")
            if (label == "failed_trace") != bool(saved.error):
                raise RuntimeError(f"Unexpected remote trace status: {label}")
            summary[label] = {"run_id": str(run.id), "share_url": client.share_run(run.id),
                              "error": saved.error}
        summary["langsmith_uploaded"] = True
    finally:
        OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
        (OUTPUTS_DIR / "langsmith_traces_summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        pg.close()
        mongo.close()
        client.close()
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    run_langsmith_demo()
