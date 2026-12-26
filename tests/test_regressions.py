"""Isolated by default; SHRAMII_TEST_DATABASES=live tests dedicated mock databases."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from unittest.mock import MagicMock
from datetime import date

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["SHRAMII_OFFLINE_TESTS"] = "1"

from src.db.postgres_store import PostgresStore
from src.db.mongo_store import MongoStore
from src.graph import build_voice_agent_graph
from src.models import ExtractedVisitDetails


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        live_databases = os.getenv("SHRAMII_TEST_DATABASES") == "live"
        self.pg = PostgresStore() if live_databases else PostgresStore("sqlite:///:memory:")
        self.mongo = MongoStore() if live_databases else MongoStore("memory://")
        self.mongo.clear()
        mock = json.loads(Path("data/mock_data.json").read_text(encoding="utf-8"))
        day = self.pg.seed_data(mock)
        self.graph = build_voice_agent_graph(self.pg, self.mongo)
        self.state = dict(visit_id="V01", customer_id="C01", customer_name="Rahul",
                          appliance="AC", visit_date=day, original_slot="09:00-11:00",
                          default_landmark="Mall", dtmf_input="1", transcript=[],
                          customer_reply="AC not cooling, near Mall, 09:00-11:00")

    def tearDown(self):
        self.pg.close()
        self.mongo.close()

    def call(self, **changes):
        return self.graph.invoke({**self.state, **changes})

    def test_cancel_removes_existing_booking(self):
        self.call()
        self.call(dtmf_input="2", customer_reply="")
        self.assertIsNone(self.pg.visit_schedule("V01"))

    def test_reschedule_updates_existing_booking(self):
        self.call()
        out = self.call(dtmf_input="3", customer_reply="AC not cooling, near Mall, 14:00-16:00")
        self.assertEqual(out["final_status"], "rescheduled")
        self.assertEqual(self.pg.visit_schedule("V01")["time_slot"], "14:00-16:00")
        self.assertEqual(len(self.pg._fetchall("SELECT * FROM final_schedule WHERE visit_id='V01'")), 1)

    def test_confirm_twice_is_idempotent(self):
        self.call()
        self.assertEqual(self.call()["final_status"], "confirmed")
        self.assertEqual(len(self.pg._fetchall("SELECT * FROM final_schedule")), 1)

    def test_cancel_after_key_three(self):
        self.assertEqual(self.call(dtmf_input="3", customer_reply="Cancel my visit")["final_status"], "cancelled")

    def test_empty_details_handoff(self):
        out = self.call(customer_reply="")
        self.assertTrue(out["handoff_required"])
        self.assertIsNone(self.pg.visit_schedule("V01"))

    def test_missing_slot_handoff(self):
        self.assertTrue(self.call(customer_reply="AC not cooling near Mall")["handoff_required"])

    def test_known_faq_has_decision_and_handoff_for_missing_details(self):
        out = self.call(customer_reply="What payment methods do you accept?")
        self.assertTrue(out["rag_answer"]["found"])
        self.assertTrue(out["handoff_required"])
        self.assertTrue(out["decision_reason"])
        self.assertIn("UPI", out["agent_reply"])

    def test_known_faq_with_complete_details_schedules(self):
        details = ExtractedVisitDetails(appliance="AC", appliance_problem="not cooling",
                    address_landmark="Mall", preferred_time_slot="09:00-11:00", intent="question")
        with patch("src.graph.extract_visit_details", return_value=details):
            out = self.call(customer_reply="What payment methods do you accept?")
        self.assertEqual(out["final_status"], "confirmed")
        self.assertIn("UPI", out["agent_reply"])
        self.assertIsNotNone(self.pg.visit_schedule("V01"))

    def test_dnd_suppresses_subsequent_outreach_without_cancelling_visit(self):
        self.call()
        self.call(customer_reply="Do not call me again")
        out = self.call()
        self.assertEqual(out["final_status"], "dnd")
        self.assertFalse(any(x["speaker"] == "calling_agent" for x in out["transcript"]))
        self.assertIsNotNone(self.pg.visit_schedule("V01"))

    def test_cancel_twice_does_not_promote_two_waiting_customers(self):
        self.call(dtmf_input="2", original_slot="14:00-16:00")
        self.call(dtmf_input="2", original_slot="14:00-16:00")
        self.assertEqual(len(self.pg._fetchall("SELECT * FROM waiting_list WHERE status='assigned'")), 1)

    def test_unqualified_technician_not_assigned(self):
        self.pg._execute("UPDATE technicians SET skills='Microwave'")
        self.assertTrue(self.call()["handoff_required"])
        self.assertIsNone(self.pg.visit_schedule("V01"))

    def test_database_failure_rolls_back_waitlist_and_cancellation(self):
        self.call(customer_reply="AC not cooling, near Mall, 11:00-13:00")
        with patch.object(self.pg, "assign_schedule", side_effect=RuntimeError("failure")):
            out = self.call(dtmf_input="2")
        self.assertTrue(out["handoff_required"])
        self.assertIsNotNone(self.pg.visit_schedule("V01"))
        self.assertEqual(self.pg._fetchall(
            f"SELECT * FROM visits WHERE visit_id LIKE {self.pg._ph()}", ("V-WL%",)), [])

    def test_model_api_error_is_not_silently_replaced(self):
        from src.llm_service import extract_visit_details
        with patch.dict(os.environ, {"SHRAMII_OFFLINE_TESTS": "0"}):
            with patch("src.llm_service._build_chat_model") as factory:
                factory.return_value.with_structured_output.side_effect = RuntimeError("API error")
                with self.assertRaises(RuntimeError):
                    extract_visit_details("AC not cooling", "AC")

    def test_rag_model_failure_requires_human(self):
        from src.rag import LocalFAQRAG
        with patch.dict(os.environ, {"SHRAMII_OFFLINE_TESTS": "0"}):
            with patch("src.llm_service._build_chat_model", side_effect=RuntimeError("API error")):
                answer = LocalFAQRAG().answer("What payment methods do you accept?")
        self.assertFalse(answer.found)
        self.assertTrue(answer.needs_human)

    def test_rag_semantic_verification_rejects_unsupported_answer(self):
        from langchain_core.runnables import RunnableLambda
        from src.models import RAGAnswer
        from src.rag import LocalFAQRAG
        with patch.dict(os.environ, {"SHRAMII_OFFLINE_TESTS": "0"}):
            with patch("src.llm_service._build_chat_model") as factory:
                factory.return_value.with_structured_output.return_value = RunnableLambda(
                    lambda _: RAGAnswer(found=False, needs_human=True, answer="Unknown"))
                answer = LocalFAQRAG().answer("Do you accept Bitcoin payment?")
        self.assertFalse(answer.found)
        self.assertTrue(answer.needs_human)

    def test_model_failure_handoff(self):
        with patch("src.graph.extract_visit_details", side_effect=RuntimeError("API unavailable")):
            out = self.call()
        self.assertTrue(out["handoff_required"])
        self.assertIsNone(self.pg.visit_schedule("V01"))

    def test_training_examples_match_schema(self):
        rows = Path("data/finetune_samples.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), 10)
        for row in rows:
            messages = json.loads(row)["messages"]
            ExtractedVisitDetails.model_validate_json(messages[-1]["content"])

    def test_postgres_dates_are_serializable_for_mongo_and_json(self):
        store = object.__new__(PostgresStore)
        store.backend = "postgresql"
        store._pg_conn = MagicMock()
        cursor = store._pg_conn.cursor.return_value.__enter__.return_value
        cursor.description = [("visit_date",)]
        cursor.fetchall.return_value = [(date(2026, 12, 27),)]
        rows = store._fetchall("SELECT visit_date FROM visits")
        self.assertEqual(rows, [{"visit_date": "2026-12-27"}])
        json.dumps(rows)


if __name__ == "__main__":
    unittest.main()
