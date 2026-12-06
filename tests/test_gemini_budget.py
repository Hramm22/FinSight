import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from app.utils import gemini_client as g


class APIError(Exception):
    code = 504


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.clients = []
        self.policies = []
        self.outcomes = []
        self.response = SimpleNamespace(text="ok")
        self.policy = g.GeminiPolicy(timeout_ms=20000, total_budget_ms=30000)
        for target, kwargs in [
            ("perf_counter", {"side_effect": lambda: self.now}),
            ("sleep", {"side_effect": self.advance}),
        ]:
            p = patch.object(g.time, target, **kwargs)
            setattr(self, target, p.start())
            self.addCleanup(p.stop)
        p = patch.object(g, "create_gemini_client", side_effect=self.create)
        self.create_mock = p.start()
        self.addCleanup(p.stop)

    def advance(self, seconds):
        self.now += seconds

    def create(self, policy):
        self.policies.append(policy)
        client = Mock()
        def request(**kwargs):
            duration, outcome = self.outcomes.pop(0)
            self.advance(duration)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        client.models.generate_content.side_effect = request
        self.clients.append(client)
        return client

    def generate(self, policy=None):
        return g.generate_content("Test", "model", "prompt", None, policy or self.policy)

    def test_success(self):
        self.outcomes = [(2, self.response)]
        self.assertIs(self.generate(), self.response)
        self.assertEqual(self.policies[0].timeout_ms, 20000)
        self.clients[0].close.assert_called_once()
        self.sleep.assert_not_called()

    def test_retry_reduced_timeout(self):
        self.outcomes = [(15, APIError()), (2, self.response)]
        self.assertIs(self.generate(), self.response)
        self.assertEqual([p.timeout_ms for p in self.policies], [20000, 14000])
        self.sleep.assert_called_once_with(1.0)
        for client in self.clients:
            client.close.assert_called_once()

    def test_no_retry_when_budget_insufficient(self):
        self.outcomes = [(20, APIError())]
        with self.assertRaises(g.GeminiBudgetExceeded):
            self.generate()
        self.assertEqual(len(self.clients), 1)
        self.sleep.assert_not_called()
        self.clients[0].close.assert_called_once()

    def test_late_success_rejected(self):
        self.outcomes = [(31, self.response)]
        with self.assertRaises(g.GeminiBudgetExceeded):
            self.generate()
        self.clients[0].close.assert_called_once()

    def test_nonretryable(self):
        error = TimeoutError("timeout")
        self.outcomes = [(2, error)]
        with self.assertRaises(TimeoutError) as caught:
            self.generate()
        self.assertIs(caught.exception, error)
        self.sleep.assert_not_called()

    def test_retry_limit(self):
        self.outcomes = [(1, APIError()), (1, APIError())]
        with self.assertRaises(APIError):
            self.generate()
        self.assertEqual(len(self.clients), 2)

    def test_zero_retry(self):
        self.outcomes = [(1, APIError())]
        with self.assertRaises(APIError):
            self.generate(g.GeminiPolicy(timeout_ms=20000, total_budget_ms=30000, max_retries=0))
        self.assertEqual(len(self.clients), 1)

    def test_invalid_policy(self):
        for kwargs in ({"total_budget_ms": 29999}, {"total_budget_ms": True},
                       {"timeout_ms": 10000.5}, {"max_retries": True},
                       {"retry_delay_seconds": float("nan")}, {"retry_delay_seconds": float("inf")}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                g.GeminiPolicy(**kwargs)

    def test_initialization_consumes_budget(self):
        original = self.create
        def slow_create(policy):
            client = original(policy)
            self.advance(25)
            return client
        self.create_mock.side_effect = slow_create
        with self.assertRaises(g.GeminiBudgetExceeded):
            self.generate()
        self.clients[0].models.generate_content.assert_not_called()
        self.clients[0].close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
