"""Seed script for the 10 visits, 3 technicians, and 4 waiting list customers."""

from __future__ import annotations

import json
from src.config import DATA_DIR
from src.db.mongo_store import MongoStore
from src.db.postgres_store import PostgresStore


def load_mock_data() -> dict:
    return json.loads((DATA_DIR / "mock_data.json").read_text(encoding="utf-8"))


def seed_all() -> str:
    pg = PostgresStore()
    mongo = MongoStore()
    mock = load_mock_data()
    vdate = pg.seed_data(mock)
    mongo.clear()
    print(f"Seeded {len(mock['customers'])} customers, {len(mock['technicians'])} technicians, "
          f"{len(mock['visits'])} visits for {vdate}, and {len(mock['waiting_list'])} waiting list entries.")
    print(f"Relational backend: {pg.backend} | Document backend: {mongo.backend}")
    pg.close()
    mongo.close()
    return vdate


if __name__ == "__main__":
    seed_all()
