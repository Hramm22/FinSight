import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from app.agents import decision_agent as d
from app.graph.briefing_graph import proposal_node
from test_sector_integration import make_state, make_stock


class DecisionGuardrailTests(unittest.TestCase):
    def setUp(self):
        self.state = make_state([make_stock()])
        self.context = d.build_decision_context(self.state)
        self.fact = d._fact(self.context["verified_stocks"][0])
        self.hold = {"action": "HOLD", "reason": "Observation", "ticker": "", "side": "", "evidence": []}
        self.trade = {"action": "PROPOSE_TRADE", "reason": "Proposal", "ticker": "005930", "side": "BUY", "evidence": [self.fact]}

    def decide(self, raw, state=None):
        state = deepcopy(self.state if state is None else state)
        original = deepcopy(state)
        if isinstance(raw, dict):
            raw = json.dumps(raw, ensure_ascii=False)
        with patch.object(d, "call_decision_llm", return_value=raw) as llm:
            result = d.make_decision(state)
        self.assertEqual(state, original)
        return result, llm.call_count

    def propose(self, decision, state=None):
        state = deepcopy(self.state if state is None else state)
        state["decision"] = deepcopy(decision)
        original = deepcopy(state)
        with patch.object(d, "call_decision_llm") as llm:
            result = proposal_node(state)["trade_proposal"]
        llm.assert_not_called()
        self.assertEqual(state, original)
        return result

    def test_normal_hold(self):
        self.assertEqual(self.decide(self.hold)[0]["action"], "HOLD")
        self.assertEqual(self.decide(self.hold)[1], 1)

    def test_valid_trade(self):
        result, calls = self.decide(self.trade)
        self.assertEqual(result["action"], "PROPOSE_TRADE")
        self.assertEqual(result["evidence"], [self.fact])
        self.assertEqual(calls, 1)

    def test_invalid_json(self):
        self.assertEqual(self.decide("not json")[0]["action"], "NO_ACTION")

    def test_invalid_evidence(self):
        self.assertEqual(self.decide({**self.trade, "evidence": ["Fake fact"]})[0]["action"], "NO_ACTION")

    def test_unknown_ticker(self):
        self.assertEqual(self.decide({**self.trade, "ticker": "999999"})[0]["action"], "NO_ACTION")

    def test_invalid_side(self):
        self.assertEqual(self.decide({**self.trade, "side": "UNKNOWN"})[0]["action"], "NO_ACTION")

    def test_missing_evidence(self):
        self.assertEqual(self.decide({**self.trade, "evidence": []})[0]["action"], "NO_ACTION")

    def test_duplicate_evidence(self):
        self.assertEqual(self.decide({**self.trade, "evidence": [self.fact, self.fact]})[0]["action"], "NO_ACTION")

    def test_invalid_ticker_type(self):
        self.assertEqual(self.decide({**self.trade, "ticker": 5930})[0]["action"], "NO_ACTION")

    def test_invalid_side_type(self):
        self.assertEqual(self.decide({**self.trade, "side": []})[0]["action"], "NO_ACTION")

    def test_partial_agent(self):
        self.state["agent_status"]["interest"] = "partial"
        result, calls = self.decide(self.trade)
        self.assertEqual((result["action"], calls), ("NO_ACTION", 0))

    def test_contradictory_macro(self):
        self.state["agent_errors"]["macro"] = "503"
        result, calls = self.decide(self.trade)
        self.assertEqual((result["action"], calls), ("NO_ACTION", 0))

    def test_contradictory_sector(self):
        self.state["agent_errors"]["sector"] = "offline"
        result, calls = self.decide(self.trade)
        self.assertEqual((result["action"], calls), ("NO_ACTION", 0))

    def test_contradictory_interest(self):
        self.state["agent_errors"]["interest"] = "offline"
        result, calls = self.decide(self.trade)
        self.assertEqual((result["action"], calls), ("NO_ACTION", 0))

    def test_duplicate_json_keys(self):
        raw = json.dumps(self.trade).replace('"action": "PROPOSE_TRADE"', '"action": "HOLD", "action": "PROPOSE_TRADE"')
        self.assertEqual(self.decide(raw)[0]["action"], "NO_ACTION")

    def test_nonfinite_json(self):
        for token in ("NaN", "Infinity", "-Infinity", "1e999"):
            with self.subTest(token=token):
                raw = json.dumps(self.trade)[:-1] + ', "extra": ' + token + '}'
                self.assertEqual(self.decide(raw)[0]["action"], "NO_ACTION")

    def test_invalid_action_type(self):
        for action in ([], {}, 1, None, True):
            with self.subTest(action=action):
                raw = json.dumps({**self.hold, "action": action})
                self.assertEqual(d.parse_decision(raw, self.context)["action"], "NO_ACTION")

    def test_no_action_reason(self):
        result, _ = self.decide({**self.hold, "action": "NO_ACTION", "reason": "UNVERIFIED_FACT_123"})
        self.assertEqual(result["action"], "NO_ACTION")
        self.assertNotIn("UNVERIFIED_FACT_123", result["reason"])

    def test_abnormal_finish(self):
        for finish in ("MAX_TOKENS", "SAFETY", None):
            with self.subTest(finish=finish):
                response = SimpleNamespace(text=json.dumps(self.trade), candidates=[SimpleNamespace(finish_reason=finish)])
                with patch.object(d, "generate_content", return_value=response):
                    self.assertEqual(d.make_decision(self.state)["action"], "NO_ACTION")

    def test_normal_finish(self):
        response = SimpleNamespace(text=json.dumps(self.hold), candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))])
        with patch.object(d, "generate_content", return_value=response):
            self.assertEqual(d.make_decision(self.state)["action"], "HOLD")

    def test_empty_response(self):
        for text in (None, "", "   "):
            with self.subTest(text=text):
                response = SimpleNamespace(text=text, candidates=[SimpleNamespace(finish_reason="STOP")])
                with patch.object(d, "generate_content", return_value=response):
                    self.assertEqual(d.make_decision(self.state)["action"], "NO_ACTION")

    def test_invalid_candidate_count(self):
        candidate = SimpleNamespace(finish_reason="STOP")
        for candidates in (None, [], [candidate, candidate]):
            with self.subTest(candidates=candidates):
                response = SimpleNamespace(text=json.dumps(self.trade), candidates=candidates)
                with patch.object(d, "generate_content", return_value=response):
                    self.assertEqual(d.make_decision(self.state)["action"], "NO_ACTION")

    def test_interest_rebuilt_once(self):
        with patch.object(d, "build_interest_json", wraps=d.build_interest_json) as rebuild:
            result, _ = self.decide(self.hold)
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(rebuild.call_count, 1)

    def test_context_failure(self):
        with patch.object(d, "build_decision_context", side_effect=RuntimeError("offline")):
            result, calls = self.decide(self.trade)
        self.assertEqual((result["action"], calls), ("NO_ACTION", 0))

    def test_proposal_invalid_side(self):
        self.assertEqual(self.propose({**self.trade, "side": "UNKNOWN"})["status"], "rejected")

    def test_proposal_invalid_evidence(self):
        self.assertEqual(self.propose({**self.trade, "evidence": ["Fake fact"]})["status"], "rejected")

    def test_proposal_invalid_action(self):
        self.assertEqual(self.propose({**self.trade, "action": "HOLD"})["status"], "rejected")

    def test_proposal_unknown_ticker(self):
        self.assertEqual(self.propose({**self.trade, "ticker": "999999"})["status"], "rejected")

    def test_proposal_missing_interest(self):
        self.state["interest_data"] = None
        self.assertEqual(self.propose(self.trade)["status"], "rejected")

    def test_proposal_tampered_sector(self):
        self.state["sector_data"]["groups"]["긍정 관찰"][0]["momentum_score"] = 999
        self.assertEqual(self.propose(self.trade)["status"], "rejected")

    def test_proposal_never_executes(self):
        for side in ("BUY", "SELL"):
            with self.subTest(side=side):
                result = self.propose({**self.trade, "side": side})
                self.assertEqual((result["status"], result["executed"], result["quantity"]), ("awaiting_approval", False, None))
                self.assertEqual(result["side"], side)
                self.assertEqual(result["evidence"], [self.fact])


if __name__ == "__main__":
    unittest.main()
