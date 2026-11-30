import json
import unittest

from app.utils.interest_score import analyze_interest_score, calculate_interest_score


class InterestScoreTests(unittest.TestCase):
    def test_score_examples(self):
        for count, rate, expected in [(2, 10, 65), (1, -20, 30), (1, 0, 30), (1, None, 30), (0, 30, 15), (1, .03, 30.02)]:
            with self.subTest(count=count, rate=rate):
                self.assertEqual(calculate_interest_score(count, rate), expected)

    def test_missing_and_zero_distinguished(self):
        missing = analyze_interest_score(1, None)
        zero = analyze_interest_score(1, 0)
        self.assertIsNone(missing['change_rate'])
        self.assertEqual(missing['score_basis'], 'news_only')
        self.assertEqual(zero['change_rate'], 0)
        self.assertEqual(zero['score_basis'], 'news_and_market')
        self.assertEqual(missing['interest_score'], zero['interest_score'])

    def test_invalid_counts(self):
        for count in [-1, True, 1.0, '1', None, 10**400]:
            with self.subTest(count=count), self.assertRaises(ValueError):
                calculate_interest_score(count, 10)

    def test_invalid_rates(self):
        for rate in [True, '10', float('nan'), float('inf'), -float('inf'), -101]:
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                calculate_interest_score(1, rate)

    def test_json_safe(self):
        for rate in [None, 0, .03, -100]:
            with self.subTest(rate=rate):
                result = analyze_interest_score(1, rate)
                self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
