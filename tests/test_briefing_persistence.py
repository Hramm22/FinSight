import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import briefing as api
from app.db.migrations import initialize_database
from app.db.briefing_metadata import encode_metadata, decode_metadata
from app.services import briefing_service as service
from app.utils.briefing_payload import build_briefing_payload, select_briefing_metadata
from test_briefing_payload import fixture


class BriefingPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.url = "sqlite:///" + str(Path(self.temp.name) / "test.db")
        self.engine = create_engine(self.url, connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        self.sessions = sessionmaker(bind=self.engine)
        self.app = FastAPI()
        self.app.include_router(api.router, prefix="/api")
        self.inputs, self.result = fixture()
        self.payload = build_briefing_payload(self.inputs, self.result)

    def create_legacy(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE briefings (id INTEGER PRIMARY KEY, created_at DATETIME, market_data TEXT NOT NULL, news_data TEXT NOT NULL, macro_analysis TEXT NOT NULL, sector_analysis TEXT NOT NULL, interest_analysis TEXT NOT NULL, ai_summary TEXT NOT NULL)")
            connection.exec_driver_sql("INSERT INTO briefings VALUES (1, '2026-07-22 16:13:35', '[]', '[]', 'old macro', 'old sector', 'old interest', 'old summary')")

    def test_migrate_legacy_preserves_row_and_is_idempotent(self):
        self.create_legacy()
        with self.engine.connect() as connection:
            before = connection.exec_driver_sql("SELECT * FROM briefings").all()
        initialize_database(self.engine)
        initialize_database(self.engine)
        with self.engine.connect() as connection:
            after = connection.exec_driver_sql("SELECT * FROM briefings").all()
            self.assertEqual([tuple(row)[:-1] for row in after], [tuple(row) for row in before])
            self.assertIsNone(after[0][-1])
            self.assertEqual(connection.exec_driver_sql("PRAGMA user_version").scalar_one(), 1)
            self.assertEqual(connection.exec_driver_sql("PRAGMA integrity_check").scalar_one(), "ok")

    def test_fresh_database(self):
        initialize_database(self.engine)
        self.assertIn("analysis_metadata", {c["name"] for c in inspect(self.engine).get_columns("briefings")})

    def test_future_version_rejected(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA user_version=2")
        with self.assertRaises(RuntimeError):
            initialize_database(self.engine)
        with self.engine.connect() as connection:
            self.assertEqual(connection.exec_driver_sql("PRAGMA user_version").scalar_one(), 2)

    def test_invalid_legacy_schema_rejected(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE briefings (id INTEGER PRIMARY KEY)")
        with self.assertRaises(RuntimeError):
            initialize_database(self.engine)
        self.assertEqual([c["name"] for c in inspect(self.engine).get_columns("briefings")], ["id"])

    def test_metadata_roundtrip_and_explicit_null(self):
        self.payload["summary_error_status"] = None
        self.payload["trade_proposal"] = None
        self.payload["supervisor_llm_disabled"] = True
        self.assertEqual(decode_metadata(encode_metadata(self.payload)), select_briefing_metadata(self.payload))
        self.assertEqual(decode_metadata(None), {})

    def test_invalid_metadata_rejected(self):
        for value in ('', '[]', '{"version":true,"data":{}}', '{"version":2,"data":{}}', '{"version":1,"data":[]}', '{"version":1,"data":{"summary_elapsed_seconds":NaN}}', '{"version":1,"data":{},"data":{}}', '{"version":1,"data":{"summary_elapsed_seconds":1e999}}'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                decode_metadata(value)

    def test_http_roundtrip_and_legacy_readback(self):
        self.create_legacy()
        initialize_database(self.engine)
        with patch.object(api, "SessionLocal", self.sessions), patch.object(api, "generate_briefing_result", return_value=self.payload), TestClient(self.app) as client:
            old = client.get("/api/briefings/1")
            self.assertEqual(old.status_code, 200)
            self.assertEqual(old.json()["ai_summary"], "old summary")
            self.assertNotIn("agent_status", old.json())
            post = client.post("/api/briefings/run")
            self.assertEqual(post.status_code, 201)
            expected = post.json()
            expected.pop("message")
            for route in (f"/api/briefings/{expected['id']}", "/api/briefings/latest"):
                response = client.get(route)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), expected)
        self.engine.dispose()
        reopened = create_engine(self.url)
        try:
            initialize_database(reopened)
            with patch.object(api, "SessionLocal", sessionmaker(bind=reopened)), TestClient(self.app) as client:
                self.assertEqual(client.get("/api/briefings/latest").json(), expected)
        finally:
            reopened.dispose()

    def test_cli_save_preserves_metadata(self):
        initialize_database(self.engine)
        with patch.object(service, "SessionLocal", self.sessions), patch.object(service, "initialize_database", lambda: initialize_database(self.engine)):
            saved = service.save_briefing(self.inputs, self.result)
        with patch.object(api, "SessionLocal", self.sessions), TestClient(self.app) as client:
            body = client.get(f"/api/briefings/{saved.id}").json()
            for key, value in select_briefing_metadata(self.payload).items():
                self.assertEqual(body[key], value)

    def test_bad_metadata_does_not_insert_row(self):
        initialize_database(self.engine)
        self.payload["summary_elapsed_seconds"] = float("nan")
        with patch.object(api, "SessionLocal", self.sessions), patch.object(api, "generate_briefing_result", return_value=self.payload), TestClient(self.app) as client:
            self.assertEqual(client.post("/api/briefings/run").status_code, 500)
            self.assertEqual(client.get("/api/briefings").json(), [])

    def test_corrupt_metadata_read_fails_explicitly(self):
        self.create_legacy()
        initialize_database(self.engine)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("UPDATE briefings SET analysis_metadata='broken'")
        with patch.object(api, "SessionLocal", self.sessions), TestClient(self.app) as client:
            self.assertEqual(client.get("/api/briefings/1").status_code, 500)
            self.assertEqual(client.get("/api/briefings/latest").status_code, 500)


if __name__ == "__main__":
    unittest.main()
