"""가짜 분석기를 주입하여 판정 분기만 검사한다. 네트워크와 DB는 사용하지 않는다."""
import unittest
from unittest.mock import Mock

from generate_correction import build_candidate, demo_input
from validate_correction import validate_candidate


def sample(key, deadline):
    text = "신청 마감: " + deadline
    return dict(id=key, source_id=22, condition_type="period", source_text=text,
                answer_deadline=deadline, answer_evidence=text)


def answer(deadline, text):
    return {"application_deadline": deadline, "evidence": text}


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.candidate = build_candidate(**demo_input())
        self.cases = [
            dict(sample("A", "2026-11-28"), review_id=1),
            sample("B", "2026-12-04"),
            sample("C", "2026-12-18 18:00"),
        ]

    @staticmethod
    def fake(text, instruction):
        value = text.split(": ", 1)[1].splitlines()[0]
        if not instruction and len(value) == 10:
            value += " 23:59"
        return answer(value, text)

    def evaluate(self, extract=None):
        # 로컬에서 실응답 분기까지 검사할 뿐 API 상태를 변경하지 않는다.
        return validate_candidate(self.candidate, self.cases,
                                  extract=extract or self.fake, simulated=False)

    def test_good_pairs(self):
        extract = Mock(side_effect=self.fake)
        result = self.evaluate(extract)
        self.assertEqual(result["status"], "verified")
        report = result["validation"]
        self.assertTrue(report["regression_passed"])
        self.assertEqual(report["fixed"], ["A", "B"])
        self.assertEqual(report["preserved"], ["C"])
        self.assertEqual(report["checked_case_ids"], ["A", "B", "C"])
        self.assertEqual(self.candidate["status"], "candidate")
        self.assertEqual(extract.call_count, 6)
        for i, case in enumerate(self.cases):
            before, after = extract.call_args_list[2*i:2*i+2]
            self.assertEqual(before.args, (case["source_text"], None))
            self.assertEqual(after.args, (case["source_text"], self.candidate["instruction"]))

    def test_simulation_never_activates(self):
        result = validate_candidate(self.candidate, self.cases, extract=self.fake)
        self.assertEqual(result["status"], "needs_review")
        self.assertFalse(result["validation"]["regression_passed"])

    def test_regression_outweighs_two_repairs(self):
        def lose_time(text, instruction):
            if instruction and "18:00" in text:
                return answer("2026-12-18", text)
            return self.fake(text, instruction)
        result = self.evaluate(lose_time)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["validation"]["regressions"], ["C"])
        self.assertFalse(result["validation"]["regression_passed"])

    def test_matching_date_but_fabricated_evidence(self):
        def fake_quote(text, instruction):
            value = self.fake(text, instruction)
            if instruction and "12-04" in text:
                value["evidence"] = "본문에 없는 문구"
            return value
        self.assertEqual(self.evaluate(fake_quote)["validation"]["unresolved"], ["B"])

    def test_irrelevant_quote_regression(self):
        self.cases[2]["source_text"] += "\n발표 예정"
        def unrelated(text, instruction):
            value = self.fake(text, instruction)
            if instruction and "18:00" in text:
                value["evidence"] = "발표 예정"
            return value
        self.assertEqual(self.evaluate(unrelated)["status"], "rejected")

    def test_no_independent_fix(self):
        del self.cases[1]
        self.assertEqual(self.evaluate()["status"], "needs_review")

    def test_no_baseline_control(self):
        self.cases.pop()
        self.assertEqual(self.evaluate()["status"], "needs_review")

    def test_all_correct_is_not_an_improvement(self):
        result = self.evaluate(lambda text, _: self.fake(text, "same"))
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["validation"]["fixed"], [])

    def test_bad_scope_or_reference_stops_before_extract(self):
        for changes in ({"id": "A"}, {"source_id": 21}, {"condition_type": "age"},
                        {"answer_evidence": "미확인"}, {"answer_deadline": "잘못된 날짜"},
                        {"source_text": self.cases[0]["source_text"]}):
            with self.subTest(changes=changes):
                backup = self.cases[-1]
                self.cases[-1] = {**backup, **changes}
                extract = Mock()
                self.assertEqual(self.evaluate(extract)["status"], "needs_review")
                extract.assert_not_called()
                self.cases[-1] = backup

    def test_incorrect_review_reference(self):
        self.cases[0]["review_id"] = 100
        self.assertEqual(self.evaluate()["status"], "needs_review")

    def test_cannot_revalidate_active_memory(self):
        self.candidate["status"] = "verified"
        self.assertEqual(self.evaluate()["status"], "needs_review")

    def test_null_answer_vs_missing_key(self):
        self.cases.append(dict(sample("D", "상시 접수"), answer_deadline=None))
        def no_deadline(text, instruction):
            if "상시" in text:
                return answer(None, text)
            return self.fake(text, instruction)
        self.assertIn("D", self.evaluate(no_deadline)["validation"]["preserved"])
        del self.cases[-1]["answer_deadline"]
        self.assertEqual(self.evaluate(no_deadline)["status"], "needs_review")

    def test_malformed_response_cannot_count_as_repair(self):
        for bad in ({}, answer("2026-02-30", ""), answer("", "")):
            result = self.evaluate(lambda *_: bad)
            self.assertEqual(result["status"], "needs_review")
            self.assertFalse(result["validation"]["regression_passed"])

    def test_service_error_no_sensitive_message(self):
        result = self.evaluate(Mock(side_effect=RuntimeError("private debug data")))
        self.assertEqual(result["status"], "needs_review")
        self.assertNotIn("private debug data", str(result))


if __name__ == "__main__":
    unittest.main()
