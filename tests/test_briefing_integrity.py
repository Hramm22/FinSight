import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import briefing as api
from app.db.database import DATABASE_PATH, engine
from app.db.briefing_metadata import encode_record_list, decode_record_list
from app.utils.public_briefing import public_briefing, PUBLIC_ERROR


class BriefingIntegrityTests(unittest.TestCase):
    def test_db_path_absolute(self):
        self.assertTrue(DATABASE_PATH.is_absolute())
        self.assertEqual(DATABASE_PATH, Path(__file__).resolve().parents[1] / "finsight.db")
        self.assertEqual(Path(engine.url.database), DATABASE_PATH)

    def test_record_list_roundtrip(self):
        for rows in ([], [{"ticker": "005930", "value": None}]):
            self.assertEqual(decode_record_list(encode_record_list(rows)), rows)

    def test_corrupt_record_list_rejected(self):
        for raw in (None, "", "broken", "{}", "[null]", '[{"x":NaN}]', '[{"x":1e999}]', '[{"x":1,"x":2}]'):
            with self.subTest(raw=raw), self.assertRaises((TypeError, ValueError)):
                decode_record_list(raw)

    def test_bad_record_list_write_rejected(self):
        for rows in ({}, [None], [{"x": float("inf")}], "[]"):
            with self.subTest(rows=rows), self.assertRaises((TypeError, ValueError)):
                encode_record_list(rows)

    def test_public_diagnostics_masked_without_mutation(self):
        secret = "ServerError: private-token-example"
        data = {"agent_errors": {"macro": secret, "sector": ""},
                "routing_log": [{"reason": "retry: " + secret, "agent": "macro"}],
                "interest_collection": {"error": secret, "issues": [secret]},
                "macro_analysis": "fallback: " + secret,
                "decision": {"action": "NO_ACTION"}}
        result = public_briefing(data)
        self.assertNotIn(secret, str(result))
        self.assertEqual(result["agent_errors"]["macro"], PUBLIC_ERROR)
        self.assertEqual(result["agent_errors"]["sector"], "")
        self.assertEqual(result["decision"], data["decision"])
        self.assertEqual(data["agent_errors"]["macro"], secret)

    def test_generation_exception_hidden(self):
        app = FastAPI()
        app.include_router(api.router)
        with patch.object(api, "generate_briefing_result", side_effect=RuntimeError("private-token-example")), TestClient(app) as client:
            response = client.post("/briefings/run")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private-token-example", response.text)


if __name__ == "__main__":
    unittest.main()
