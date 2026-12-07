import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from copy import deepcopy

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.api import briefing as api
from app.services import briefing_service as service
from app.db import briefing_repository as repository
from app.db.migrations import initialize_database
from app.utils.briefing_payload import build_briefing_payload
from test_briefing_payload import fixture


class BriefingRefactorTests(unittest.TestCase):
    def test_common_analysis_preserves_payload_and_invokes_once(self):
        inputs, graph = fixture()
        original = deepcopy(inputs)
        invoke = MagicMock(return_value=graph)
        result = service.analyze_briefing_data(inputs, invoke=invoke)
        invoke.assert_called_once_with(inputs)
        self.assertEqual(result, build_briefing_payload(inputs, graph))
        self.assertEqual(inputs, original)

    def test_api_delegates_common_analysis(self):
        inputs, graph = fixture()
        with patch.object(api, "create_briefing_data", return_value=inputs) as collect, patch.object(api, "analyze_briefing_data", return_value=graph) as analyze:
            self.assertIs(api.generate_briefing_result(), graph)
        collect.assert_called_once_with()
        analyze.assert_called_once_with(inputs, invoke=api.briefing_graph.invoke)

    def test_api_and_cli_delegate_repository(self):
        inputs, graph = fixture()
        payload = build_briefing_payload(inputs, graph)
        with patch.object(api, "persist_briefing") as save:
            api.save_briefing(payload)
            save.assert_called_once_with(payload, session_factory=api.SessionLocal)
        with patch.object(service, "persist_briefing") as save, patch.object(service, "initialize_database") as init:
            service.save_briefing(inputs, graph)
            init.assert_called_once_with()
            save.assert_called_once_with(payload, session_factory=service.SessionLocal)

    def test_repository_rolls_back_and_closes_on_commit_failure(self):
        inputs, graph = fixture()
        db = MagicMock()
        manager = MagicMock()
        manager.__enter__.return_value = db
        db.commit.side_effect = RuntimeError("commit failed")
        with self.assertRaises(RuntimeError):
            repository.persist_briefing(build_briefing_payload(inputs, graph), session_factory=lambda: manager)
        db.rollback.assert_called_once_with()
        manager.__exit__.assert_called_once()

    def test_api_and_cli_persist_same_data(self):
        inputs, graph = fixture()
        payload = build_briefing_payload(inputs, graph)
        with tempfile.TemporaryDirectory() as directory:
            engine = create_engine("sqlite:///" + str(Path(directory) / "test.db"))
            try:
                initialize_database(engine)
                sessions = sessionmaker(bind=engine)
                with patch.object(api, "SessionLocal", sessions), patch.object(service, "SessionLocal", sessions), patch.object(service, "initialize_database", lambda: initialize_database(engine)):
                    first = api.serialize_briefing(api.save_briefing(payload))
                    second = api.serialize_briefing(service.save_briefing(inputs, graph))
                self.assertNotEqual(first["id"], second["id"])
                self.assertEqual({k:v for k,v in first.items() if k not in ("id", "created_at")}, {k:v for k,v in second.items() if k not in ("id", "created_at")})
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
