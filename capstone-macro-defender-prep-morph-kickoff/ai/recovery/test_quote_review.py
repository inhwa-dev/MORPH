"""짧은 원문 인용은 보류하되 오답·근거 훼손은 거절한다. 외부 호출 없음."""
import unittest

from generate_correction import build_candidate, demo_input
from validate_correction import validate_candidate


class QuoteReviewTest(unittest.TestCase):
    def evaluate(self, quote, *, changed_date=False, simulated=False):
        candidate = build_candidate(**demo_input())
        cases = []
        for key, date in (("A", "2027-01-02"), ("B", "2027-01-05"), ("C", "2027-01-10 16:00")):
            gold = "신청 마감: " + date
            cases.append(dict(id=key, source_id=candidate["scope"]["source_ids"][0],
                              condition_type="period", source_text=gold + "\n발표 예정",
                              answer_deadline=date, answer_evidence=gold))
        cases[0]["review_id"] = candidate["source_review_id"]

        def extract(text, instruction):
            gold = text.splitlines()[0]
            date = gold.split(": ", 1)[1]
            evidence = gold
            if not instruction and len(date) == 10:
                date += " 23:59"
            if instruction and "16:00" in text:
                evidence = quote
                if changed_date:
                    date = date[:10]
            return {"application_deadline": date, "evidence": evidence}

        # 로컬 상태 분기만 검사하며 저장 함수는 호출하지 않는다.
        return validate_candidate(candidate, cases, extract=extract, simulated=simulated)

    def test_shorter_is_neither_rejection_nor_automatic_success(self):
        for quote in ("2027-01-10 16:00", "신청 마감: 2027-01-10", "16:00"):
            with self.subTest(quote=quote):
                result = self.evaluate(quote)
                self.assertEqual(result["status"], "needs_review")
                report = result["validation"]
                self.assertEqual(report["unresolved"], ["C"])
                self.assertFalse(report["regression_passed"])
                self.assertEqual(report["regressions"], [])

    def test_full_reference_still_passes_with_whitespace_changes(self):
        self.assertEqual(self.evaluate("신청  마감: 2027-01-10 16:00")["status"], "verified")

    def test_unrelated_absent_and_invented_quotes_remain_regressions(self):
        for quote in ("발표 예정", "", " ", None, "마감은 1월 말"):
            with self.subTest(quote=quote):
                self.assertEqual(self.evaluate(quote)["status"], "rejected")

    def test_losing_time_still_rejects(self):
        self.assertEqual(self.evaluate("2027-01-10", changed_date=True)["status"], "rejected")

    def test_simulation_still_cannot_activate(self):
        result = self.evaluate("신청 마감: 2027-01-10 16:00", simulated=True)
        self.assertEqual(result["status"], "needs_review")
        self.assertFalse(result["validation"]["regression_passed"])
