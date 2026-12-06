import unittest
from datetime import date, timedelta
from copy import deepcopy
from unittest.mock import patch
from app.agents import interest_agent as a
from app.utils.interest_score import analyze_interest_score


import json
from app.agents import decision_agent as d, supervisor_agent as s
from app.graph import briefing_graph as g
from app.utils.formatter import format_final_briefing


def candidate(ticker='005930', rate=10.0, count=1):
    return {'ticker': ticker, 'name': 'Samsung' + ticker, 'market': 'KOSPI',
            'current_price': 100000 if rate is not None else None,
            'price_date': date.today().isoformat() if rate is not None else None,
            'price_source': 'pykrx_daily' if rate is not None else None,
            'price_status': 'success' if rate is not None else 'unavailable',
            **analyze_interest_score(count, rate),
            'news_evidence': [f'News {ticker} {i}' for i in range(count)],
            'reason': 'fixture'}


def collection(rows, status='success', error=''):
    return {'candidates': rows, 'status': status, 'error': error}


def state():
    return {'agent_attempts': {'macro': 1, 'sector': 1, 'interest': 1},
            'agent_status': {'macro': 'success', 'sector': 'success', 'interest': 'success'},
            'agent_errors': {'macro': '', 'sector': '', 'interest': ''},
            'macro_analysis': 'Macro', 'sector_analysis': 'Sector', 'interest_analysis': 'Interest'}


class InterestIntegrationTests(unittest.TestCase):
    def test_node_passes_all_verified_candidates(self):
        rows = [candidate(f'{i:06d}') for i in range(1, 8)]
        with patch.object(g, 'collect_market_interest', return_value=collection(rows)):
            result = g.interest_node(state())
        self.assertEqual(result['agent_status']['interest'], 'success')
        self.assertEqual(len(result['interest_candidates']), 7)
        self.assertEqual(len(result['interest_data']['top_candidates']), 5)
        self.assertTrue(d.verify_interest_data(result))

    def test_node_isolates_invalid_candidates(self):
        invalid = candidate('000660')
        invalid['interest_score'] = 999
        with patch.object(g, 'collect_market_interest', return_value=collection([candidate(), invalid])):
            result = g.interest_node(state())
        self.assertEqual(result['agent_status']['interest'], 'partial')
        self.assertEqual(len(result['interest_candidates']), 1)

    def test_retry_failure_clears_stale_data(self):
        initial = state()
        with patch.object(g, 'collect_market_interest', return_value=collection([candidate()])):
            initial.update(g.interest_node(initial))
        original = deepcopy(initial)
        with patch.object(g, 'collect_market_interest', side_effect=RuntimeError('offline')):
            result = g.interest_node(initial)
        self.assertEqual(result['agent_status']['interest'], 'error')
        self.assertEqual(result['interest_candidates'], [])
        self.assertIsNone(result['interest_data'])
        self.assertEqual(initial, original)

    def test_supervisor_retry_policy(self):
        for status in ['partial', 'error', 'unknown']:
            with self.subTest(status=status):
                initial = state()
                initial['agent_status']['interest'] = status
                with patch.object(s, 'call_supervisor_llm') as llm:
                    result = s.supervisor_node(initial)
                llm.assert_not_called()
                self.assertEqual(result['next_agent'], 'interest')
                self.assertEqual(result['agent_attempts']['interest'], 2)
                initial.update(result)
                self.assertNotIn('interest', s.get_available_agents(initial))

    def test_no_data_not_retried_by_llm(self):
        initial = state()
        initial['agent_status']['interest'] = 'no_data'
        with patch.object(s, 'call_supervisor_llm', return_value={'next_agent': 'interest', 'reason': 'retry'}) as llm:
            result = s.supervisor_node(initial)
        self.assertNotIn('interest', llm.call_args.args[0]['allowed_decisions'])
        self.assertEqual(result['next_agent'], 'summary')

    def test_decision_rejects_tampering(self):
        for field, value in [('interest_score', 999), ('change_rate', float('inf')), ('news_evidence', [])]:
            with self.subTest(field=field):
                initial = state()
                with patch.object(g, 'collect_market_interest', return_value=collection([candidate()])):
                    initial.update(g.interest_node(initial))
                initial['interest_candidates'] = deepcopy(initial['interest_candidates'])
                initial['interest_candidates'][0][field] = value
                self.assertFalse(d.verify_interest_data(initial))
                with patch.object(d, 'call_decision_llm') as llm:
                    result = d.make_decision(initial)
                llm.assert_not_called()
                self.assertEqual(result['action'], 'NO_ACTION')

    def test_proposal_status_gate(self):
        for status in ['partial', 'error', 'no_data', None]:
            with self.subTest(status=status):
                initial = state()
                initial['agent_status']['interest'] = status
                initial['decision'] = {'ticker': '005930', 'side': 'BUY', 'reason': 'fixture', 'evidence': []}
                initial['market_data'] = [{'ticker': '005930'}]
                self.assertEqual(g.proposal_node(initial)['trade_proposal']['status'], 'rejected')

    def test_proposal_never_executes(self):
        from test_sector_integration import make_state, make_stock
        initial = make_state([make_stock()])
        fact = d._fact(d.build_decision_context(initial)["verified_stocks"][0])
        initial['decision'] = {'action': 'PROPOSE_TRADE', 'ticker': '005930',
                               'side': 'BUY', 'reason': 'fixture', 'evidence': [fact]}
        proposal = g.proposal_node(initial)['trade_proposal']
        self.assertEqual(proposal['status'], 'awaiting_approval')
        self.assertIs(proposal['executed'], False)
        self.assertIsNone(proposal['quantity'])

    def run_graph(self, responses):
        def summary(macro, sector, interest, **kwargs):
            return {"final_summary": format_final_briefing(macro, sector, interest, 'Test summary', **kwargs), "summary_status": "success", "summary_error": "", "summary_error_status": None, "summary_elapsed_seconds": 0.0, "summary_model": "fixture"}
        market = [{'ticker': '005930', 'name': 'Samsung', 'current_price': 100000, 'month_return': 10.0, 'three_month_return': 20.0, 'year_return': 50.0}]
        with patch.object(g, 'collect_market_interest', side_effect=responses) as collector, patch.object(g, 'analyze_macro_with_status', return_value={'analysis': 'Macro', 'status': 'success', 'error': ''}), patch.object(s, 'call_supervisor_llm', return_value={'next_agent': 'summary', 'reason': 'done'}), patch.object(d, 'call_decision_llm', return_value=json.dumps({'action': 'HOLD', 'reason': 'fixture', 'ticker': '', 'side': '', 'evidence': []})) as llm, patch.object(g, 'create_final_summary_with_status', side_effect=summary):
            result = g.briefing_graph.invoke({'news_data': [], 'market_data': market}, config={'recursion_limit': 20})
        return result, collector.call_count, llm.call_count

    def test_full_graph_retry_recovers(self):
        result, calls, llm = self.run_graph([collection([candidate(rate=None)], 'partial', 'offline'), collection([candidate()])])
        self.assertEqual(calls, 2)
        self.assertEqual(result['agent_status']['interest'], 'success')
        self.assertTrue(d.verify_interest_data(result))
        self.assertEqual(result['decision']['action'], 'HOLD')
        self.assertEqual(llm, 1)

    def test_full_graph_terminal_failure(self):
        result, calls, llm = self.run_graph([collection([candidate(rate=None)], 'partial', 'offline'), RuntimeError('offline')])
        self.assertEqual(calls, 2)
        self.assertEqual(llm, 0)
        self.assertEqual(result['decision']['action'], 'NO_ACTION')
        self.assertIsNone(result['interest_data'])
        self.assertEqual(result['interest_candidates'], [])
        self.assertIn(a.ERROR_NOTICE, result['final_summary'])
        self.assertIsNone(result.get('trade_proposal'))

    def test_full_graph_no_data(self):
        result, calls, llm = self.run_graph([collection([], 'no_data')])
        self.assertEqual(calls, 1)
        self.assertEqual(llm, 0)
        self.assertEqual(result['decision']['action'], 'NO_ACTION')
        self.assertIn(a.NO_DATA_NOTICE, result['final_summary'])
