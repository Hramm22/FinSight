
import unittest

from app.agents.sector_agent import (
    NO_DATA_NOTICE,
    ERROR_NOTICE,
    PARTIAL_NOTICE,
    analyze_sector_with_status,
)

from app.utils.formatter import (
    format_final_briefing,
    format_interest_compact,
    format_macro_compact,
    format_sector_compact,
)


def make_stock(
    ticker="005930",
    name="삼성전자",
    month=10.0,
    three_month=20.0,
    year=50.0,
    price=100000,
):
    return {
        "ticker": ticker,
        "name": name,
        "current_price": price,
        "month_return": month,
        "three_month_return": three_month,
        "year_return": year,
    }


class FormatterV2Tests(unittest.TestCase):

    def test_macro_deduplication(self):
        text = (
            "시장 흐름: 금리 변화\n"
            "시장 흐름: 금리 변화\n"
            "시장 흐름: 반도체"
        )

        result = format_macro_compact(text)

        self.assertEqual(result.count("금리 변화"), 1)
        self.assertIn("반도체", result)

    def test_sector_omits_empty_groups_and_keeps_numbers(self):
        text = """강세 흐름
- 확인된 종목은 없습니다.

주의 관찰
- 삼성전자(005930): 모멘텀 점수 -12.5, 1개월 -3.2%, 3개월 -7.1%, 1년 1.0%

약세 흐름
- 확인된 종목은 없습니다."""

        result = format_sector_compact(text)

        self.assertIn("주의 관찰 (1개)", result)
        self.assertIn("모멘텀 점수 -12.5", result)
        self.assertIn("1개월 -3.2%", result)
        self.assertNotIn("강세 흐름", result)
        self.assertNotIn("약세 흐름", result)

    def test_interest_preserves_candidate_evidence(self):
        text = """오늘의 관심 종목 TOP5
① 예시기업(123456)
구분: 뉴스 기반 관심 종목
선정 근거:
- 뉴스 언급: 2회
- 등락률: 5.5%
- 관심도 점수: 7.5"""

        result = format_interest_compact(text)

        self.assertIn("예시기업(123456)", result)
        self.assertIn("뉴스 언급: 2회", result)
        self.assertIn("관심도 점수: 7.5", result)

    def test_empty_interest(self):
        self.assertIn(
            "없습니다",
            format_interest_compact(
                "오늘의 관심 종목 TOP5\n"
                "확인된 관심 후보 종목은 없습니다."
            ),
        )

    def test_final_output_no_internal_logs(self):
        result = format_final_briefing(
            "시장 흐름: 반도체",
            "주의 관찰\n"
            "- 예시기업(123456): 모멘텀 점수 1.0",
            "",
            "확인된 흐름을 요약했습니다.",
        )

        self.assertIn(
            "FinSight | AI 시장 브리핑",
            result,
        )

        self.assertIn(
            "확인된 흐름을 요약했습니다.",
            result,
        )

        self.assertNotIn("routing_log", result)
        self.assertNotIn("agent_attempts", result)

    def test_macro_accepts_emoji_headers(self):
        text = (
            "1️⃣ 시장 흐름: 증시 관련 이슈\n"
            "2️⃣ 시장 흐름: 금리 관련 이슈\n"
            "3️⃣ 시장 흐름: 환율 관련 이슈"
        )

        self.assertEqual(
            format_macro_compact(text),
            "1. 증시 관련 이슈\n"
            "2. 금리 관련 이슈\n"
            "3. 환율 관련 이슈",
        )

        self.assertEqual(
            format_macro_compact(
                "1\u20e3 시장 흐름: 증시 관련 이슈"
            ),
            "1. 증시 관련 이슈",
        )

    def test_macro_ignores_evidence_news(self):
        text = (
            "1️⃣ 시장 흐름: 증시 관련 이슈\n"
            "근거 뉴스:\n"
            "- 오늘의 시장 흐름: 반도체 투자 확대\n"
            "- 시장 흐름: 금리 인상\n"
            "- 2️⃣ 시장 흐름: 환율 상승"
        )

        self.assertEqual(
            format_macro_compact(text),
            "1. 증시 관련 이슈",
        )

        briefing = format_final_briefing(
            text,
            "",
            "",
            "요약",
        )

        self.assertNotIn("반도체 투자 확대", briefing)
        self.assertNotIn("금리 인상", briefing)
        self.assertNotIn("환율 상승", briefing)

    def test_macro_ignores_description_lines(self):
        text = (
            "시장 흐름: 금리 관련 이슈\n"
            "확인 내용: 시장 흐름: 환율 변동\n"
            "오늘의 시장 흐름: 주가 상승"
        )

        self.assertEqual(
            format_macro_compact(text),
            "1. 금리 관련 이슈",
        )

    def test_macro_rejects_empty_flow(self):
        for text in (
            "시장 흐름:",
            "시장 흐름:   ",
            "1️⃣ 시장 흐름:",
            "2️⃣ 시장 흐름:   ",
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    format_macro_compact(text),
                    "확인된 주요 시장 흐름이 없습니다.",
                )

    def make_sector_briefing(self, market_data):
        result = analyze_sector_with_status(
            market_data
        )

        briefing = format_final_briefing(
            macro_analysis="시장 흐름: 증시 관련 이슈",
            sector_analysis=result["analysis"],
            interest_analysis="",
            ai_summary="종합 요약 테스트",
        )

        return result, briefing

    def test_sector_success_preserves_original_format(self):
        result, briefing = self.make_sector_briefing([
            make_stock()
        ])

        self.assertEqual(result["status"], "success")

        expected = (
            "■ 긍정 관찰 (1개)\n"
            "  • 삼성전자(005930): 모멘텀 점수 21.0, "
            "1개월 10.0%, 3개월 20.0%, 1년 50.0%"
        )

        compact = format_sector_compact(
            result["analysis"]
        )

        self.assertEqual(compact, expected)
        self.assertIn(expected, briefing)

        self.assertNotIn(PARTIAL_NOTICE, briefing)
        self.assertNotIn(NO_DATA_NOTICE, briefing)
        self.assertNotIn(ERROR_NOTICE, briefing)

    def test_sector_partial_preserves_notice_and_counts(self):
        result, briefing = self.make_sector_briefing([
            make_stock(),
            make_stock(
                ticker="035420",
                name="NAVER",
                month=None,
            ),
        ])

        self.assertEqual(result["status"], "partial")

        self.assertIn(PARTIAL_NOTICE, briefing)

        self.assertIn(
            "입력 2개 / 분석 성공 1개 / 검증 실패 1개",
            briefing,
        )

        self.assertIn("삼성전자(005930)", briefing)
        self.assertIn("모멘텀 점수 21.0", briefing)
        self.assertNotIn("NAVER", briefing)

        self.assertEqual(
            briefing.count(PARTIAL_NOTICE),
            1,
        )

        self.assertLess(
            briefing.index(PARTIAL_NOTICE),
            briefing.index("■ 긍정 관찰"),
        )

    def test_sector_no_data_preserves_notice(self):
        result, briefing = self.make_sector_briefing([])

        self.assertEqual(result["status"], "no_data")

        self.assertEqual(
            format_sector_compact(
                result["analysis"]
            ),
            NO_DATA_NOTICE,
        )

        self.assertIn(NO_DATA_NOTICE, briefing)
        self.assertNotIn(ERROR_NOTICE, briefing)

        self.assertNotIn(
            "분석 가능한 종목이 없습니다.",
            briefing,
        )

    def test_sector_error_preserves_notice_and_counts(self):
        result, briefing = self.make_sector_briefing([
            make_stock(month=float("nan"))
        ])

        self.assertEqual(result["status"], "error")

        expected = (
            f"{ERROR_NOTICE}\n"
            "입력 1개 / 검증 실패 1개"
        )

        self.assertEqual(
            format_sector_compact(
                result["analysis"]
            ),
            expected,
        )

        self.assertIn(expected, briefing)
        self.assertNotIn("삼성전자", briefing)
        self.assertNotIn("■ 긍정 관찰", briefing)

    def test_sector_internal_error_safe_output(self):
        result, briefing = self.make_sector_briefing(
            None
        )

        self.assertEqual(result["status"], "error")
        self.assertIsNone(result["sector_data"])

        self.assertIn(ERROR_NOTICE, briefing)

        self.assertNotIn("Traceback", briefing)
        self.assertNotIn("TypeError", briefing)
        self.assertNotIn("sector_agent.py", briefing)

        self.assertNotIn(
            "시장 데이터는 list 형식이어야 합니다.",
            briefing,
        )

    def test_sector_rejects_malformed_count_lines(self):
        cases = [
            (
                PARTIAL_NOTICE,
                "입력 2개 / 분석 성공 1개 / "
                "검증 실패 1개 내부 오류 로그",
            ),
            (
                PARTIAL_NOTICE,
                "입력 -2개 / 분석 성공 1개 / "
                "검증 실패 1개",
            ),
            (
                PARTIAL_NOTICE,
                "입력 2개 / 검증 실패 1개",
            ),
            (
                ERROR_NOTICE,
                "입력 1개 / 검증 실패 1개 Traceback",
            ),
            (
                ERROR_NOTICE,
                "입력 2개 / 분석 성공 1개 / "
                "검증 실패 1개",
            ),
        ]

        for notice, malformed in cases:
            with self.subTest(malformed=malformed):
                text = (
                    f"{notice}\n"
                    f"{malformed}"
                )

                result = format_sector_compact(text)

                self.assertEqual(result, notice)
                self.assertNotIn(malformed, result)

    def test_sector_terminal_status_blocks_stock_output(self):
        cases = [
            NO_DATA_NOTICE,
            ERROR_NOTICE,
        ]

        for notice in cases:
            with self.subTest(notice=notice):
                text = (
                    f"{notice}\n\n"
                    "강세 흐름\n"
                    "- 삼성전자(005930): 모멘텀 점수 99.0"
                )

                result = format_sector_compact(text)

                self.assertEqual(result, notice)
                self.assertNotIn("삼성전자", result)
                self.assertNotIn("99.0", result)

    def test_sector_ignores_summary_and_comment_bullets(self):
        for heading in (
            "종합",
            "Sector Agent 코멘트",
        ):
            with self.subTest(heading=heading):
                text = (
                    "긍정 관찰\n"
                    "- 삼성전자(005930): 모멘텀 점수 21.0\n\n"
                    f"{heading}\n"
                    "- 전체 시장의 변동성이 확대되었습니다."
                )

                result = format_sector_compact(text)

                self.assertIn(
                    "■ 긍정 관찰 (1개)",
                    result,
                )

                self.assertIn(
                    "삼성전자(005930)",
                    result,
                )

                self.assertNotIn(
                    "전체 시장의 변동성이 확대되었습니다.",
                    result,
                )

                self.assertNotIn(
                    "긍정 관찰 (2개)",
                    result,
                )


if __name__ == "__main__":
    unittest.main()
