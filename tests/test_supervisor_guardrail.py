import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from app.agents import supervisor_agent as s


def complete():
    return {
        "agent_attempts": dict.fromkeys(s.AGENTS, 1),
        "agent_status": dict.fromkeys(s.AGENTS, "success"),
        "agent_errors": dict.fromkeys(s.AGENTS, ""),
        **{f"{agent}_analysis": "정상 분석" for agent in s.AGENTS},
    }


def response(text='{"next_agent":"summary","reason":"충분"}', finish="STOP"):
    return SimpleNamespace(text=text, candidates=[SimpleNamespace(finish_reason=finish)])


class SupervisorGuardrailTests(unittest.TestCase):
    def test_normal_response(self):
        with patch.object(s, "generate_content", return_value=response()):
            self.assertEqual(s.call_supervisor_llm({})["next_agent"], "summary")

    def test_enum_finish_reason(self):
        with patch.object(s, "generate_content", return_value=response(finish=SimpleNamespace(name="STOP"))):
            self.assertEqual(s.call_supervisor_llm({})["next_agent"], "summary")

    def test_bad_finish_reason(self):
        for finish in (None, "MAX_TOKENS", "SAFETY", "OTHER"):
            with self.subTest(finish=finish), patch.object(s, "generate_content", return_value=response(finish=finish)):
                with self.assertRaises(ValueError):
                    s.call_supervisor_llm({})

    def test_candidate_count(self):
        for candidates in (None, [], [SimpleNamespace(finish_reason="STOP")] * 2):
            with self.subTest(candidates=candidates), patch.object(s, "generate_content", return_value=SimpleNamespace(text="{}", candidates=candidates)):
                with self.assertRaises(ValueError):
                    s.call_supervisor_llm({})

    def test_bad_json_and_text(self):
        for text in (None, 123, " ", "[]", "{", '{"next_agent":"macro","next_agent":"summary"}', '{"reason":NaN}'):
            with self.subTest(text=text), patch.object(s, "generate_content", return_value=response(text)):
                with self.assertRaises(ValueError):
                    s.call_supervisor_llm({})

    def test_bad_response_fallback(self):
        state = complete()
        with patch.object(s, "generate_content", return_value=response(finish="MAX_TOKENS")) as llm:
            result = s.supervisor_node(state)
            self.assertEqual(result["next_agent"], "summary")
            self.assertTrue(result["supervisor_llm_disabled"])
            self.assertEqual(s.supervisor_node({**state, **result})["next_agent"], "summary")
        llm.assert_called_once()

    def test_macro_partial_and_no_data(self):
        for status in ("partial", "no_data"):
            state = complete()
            state["agent_status"]["macro"] = status
            self.assertNotIn("macro", s.get_available_agents(state))
            self.assertIn("macro", s.get_quality_issues(state))

    def test_structured_news_terminal_failure(self):
        for status in ("partial", "error", "no_data"):
            state = complete()
            state["news_collection"] = {"status": status}
            state["macro_news_collection"] = deepcopy(state["news_collection"])
            state["agent_status"]["macro"] = "fallback"
            with self.subTest(status=status), patch.object(s, "validate_news_collection", return_value=status), patch.object(s, "call_supervisor_llm") as llm:
                result = s.supervisor_node(state)
                self.assertEqual(result["next_agent"], "summary")
                self.assertEqual(result["agent_attempts"]["macro"], 1)
                llm.assert_not_called()

    def test_invalid_news_metadata(self):
        state = complete()
        state["require_cross_collection"] = True
        for metadata in (None, {"status":"success"}):
            state["news_collection"] = metadata
            self.assertNotIn("macro", s.get_available_agents(state))

    def test_news_snapshot_mismatch(self):
        state = complete()
        state.update(news_collection={"status":"success"}, macro_news_collection={"status":"partial"})
        with patch.object(s, "validate_news_collection", return_value="success"):
            self.assertNotIn("macro", s.get_available_agents(state))

    def test_valid_news_allows_macro_recovery(self):
        state = complete()
        state.update(news_collection={"status":"success"}, macro_news_collection={"status":"success"})
        state["agent_status"]["macro"] = "fallback"
        with patch.object(s, "validate_news_collection", return_value="success"), patch.object(s, "call_supervisor_llm") as llm:
            self.assertEqual(s.supervisor_node(state)["next_agent"], "macro")
            llm.assert_not_called()

    def test_interest_recovery_before_terminal_news_summary(self):
        state = complete()
        state["news_collection"] = {"status":"error"}
        state["agent_status"].update(macro="error", interest="partial")
        with patch.object(s, "validate_news_collection", return_value="error"), patch.object(s, "call_supervisor_llm") as llm:
            self.assertEqual(s.supervisor_node(state)["next_agent"], "interest")
            llm.assert_not_called()

    def test_success_error_conflict_and_unknown_status(self):
        for agent in s.AGENTS:
            state = complete()
            state["agent_errors"][agent] = "offline"
            self.assertIn(agent, s.get_quality_issues(state))
            state["agent_errors"][agent] = ""
            state["agent_status"][agent] = "unknown"
            self.assertIn(agent, s.get_quality_issues(state))

    def test_mandatory_first_attempt_despite_news_failure(self):
        state = {"news_collection": {"status":"error"}}
        with patch.object(s, "call_supervisor_llm") as llm:
            for agent in s.AGENTS:
                result = s.supervisor_node(state)
                self.assertEqual(result["next_agent"], agent)
                state.update(result)
            llm.assert_not_called()

    def test_semantic_retry_and_input_immutability(self):
        state = complete()
        original = deepcopy(state)
        with patch.object(s, "call_supervisor_llm", return_value={"next_agent":"macro", "reason":"근거 부족"}):
            result = s.supervisor_node(state)
        self.assertEqual(result["agent_attempts"]["macro"], 2)
        self.assertEqual(result["quality_feedback"]["macro"], "근거 부족")
        self.assertEqual(state, original)
        self.assertNotIn("macro", s.get_available_agents({**state, **result}))


if __name__ == "__main__":
    unittest.main()
