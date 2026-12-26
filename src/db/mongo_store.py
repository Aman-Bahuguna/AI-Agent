"""MongoDB document store (explicit in-memory storage for regression tests).

Stores flexible, semi-structured AI artifacts:
- call_transcripts
- extracted_json
- agent_decision_logs
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from src.config import MONGODB_DB, MONGODB_URI


class MongoStore:
    """MongoDB for demos; explicit in-memory storage for isolated tests."""

    def __init__(self, uri: str = MONGODB_URI, db_name: str = MONGODB_DB):
        self.uri = uri
        self.db_name = db_name
        self.backend = "local_jsonl"
        self._client = None
        self._col = None
        self._connect()

    def _connect(self) -> None:
        if self.uri == "memory://":
            self.backend = "memory"
            self._records = []
            return
        try:
            from pymongo import MongoClient

            client = MongoClient(self.uri, serverSelectionTimeoutMS=1500)
            client.admin.command("ping")
            self._client = client
            self._col = client[self.db_name]["agent_runs"]
            self.backend = "mongodb"
            return
        except Exception as exc:
            if 'client' in locals():
                client.close()
            raise RuntimeError("MongoDB is required. Start the local database and check MONGODB_URI.") from exc

    def clear(self) -> None:
        if self.backend == "memory":
            self._records.clear()
            return
        if self.backend == "mongodb":
            self._col.delete_many({})

    def save_run_document(self, doc: dict[str, Any]) -> str:
        doc_id = doc.get("_id") or f"DOC-{uuid.uuid4().hex[:8]}"
        record = {
            "_id": doc_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **doc,
        }
        if self.backend == "memory":
            self._records.append(record)
        elif self.backend == "mongodb":
            self._col.insert_one(record)
        return doc_id

    def get_all_documents(self) -> list[dict[str, Any]]:
        if self.backend == "memory":
            return list(self._records)
        if self.backend == "mongodb":
            return list(self._col.find({}))
        raise RuntimeError("Unsupported document backend")

    def find_human_handoffs(self) -> list[dict[str, Any]]:
        """Equivalent MongoDB query: db.agent_runs.find({'handoff_required': True})."""
        if self.backend == "mongodb":
            return list(self._col.find({"handoff_required": True}))
        return [d for d in self.get_all_documents() if d.get("handoff_required") is True]

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
