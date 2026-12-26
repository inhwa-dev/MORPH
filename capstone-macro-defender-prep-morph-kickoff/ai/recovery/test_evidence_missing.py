"""마감값이 맞고 근거만 빠진 사례를 분리한다. 네트워크/DB 불필요."""
import unittest
from generate_correction import build_candidate, demo_input
from validate_correction import validate_candidate


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.data = demo_input()
        self.quote = "모집은 정원 충원 시까지입니다."
        self.data["source_text"] = "모집 안내\n" + self.quote
        self.review = self.data["review"]
        self.review.update(error_type="EVIDENCE_MISSING", correct_value=None,
                           correct_evidence_quote=self.quote)
        self.condition = self.data["condition"]
        self.condition.update(value=None, evidence={"quote": ""})

    def test_explicit_null_with_confirmed_quote(self):
        candidate = build_candidate(**self.data)
        self.assertEqual(candidate["error_type"], "EVIDENCE_MISSING")
        self.assertEqual(candidate["status"], "candidate")
        self.assertNotIn(self.quote, candidate["instruction"])
        self.assertIn("null", candidate["instruction"])

    def test_date_present_without_evidence(self):
        self.data["source_text"] = "신청 마감: 2027. 3. 10."
        self.review.update(correct_value={"end": "2027-03-10"},
                           correct_evidence_quote=self.data["source_text"])
        self.condition.update(value={"end": "2027-03-10"}, evidence=None)
        self.assertEqual(build_candidate(**self.data)["error_type"], "EVIDENCE_MISSING")

    def test_missing_or_unconfirmed_answer_is_not_explicit_null(self):
        for value in ("", "  ", {"end": None}):
            self.review["correct_value"] = value
            self.assertIsNone(build_candidate(**self.data))
        del self.review["correct_value"]
        self.assertIsNone(build_candidate(**self.data))

    def test_missing_or_invented_reference(self):
        for quote in ("", " ", None, "신청은 다음 주까지입니다."):
            self.review["correct_evidence_quote"] = quote
            self.assertIsNone(build_candidate(**self.data))
        self.review["correct_evidence_quote"] = self.quote
        del self.data["source_text"]
        self.assertIsNone(build_candidate(**self.data))

    def test_present_quote_is_not_missing(self):
        for quote in (self.quote, "다른 문구", "존재하지 않는 근거"):
            self.condition["evidence"] = {"quote": quote}
            self.assertIsNone(build_candidate(**self.data))

    def test_omitted_evidence_field_is_not_confirmed(self):
        del self.condition["evidence"]
        self.assertIsNone(build_candidate(**self.data))

    def test_wrong_date_takes_priority(self):
        self.data["source_text"] = "접수 마감은 2027년 3월 10일입니다."
        self.review.update(correct_value="2027-03-10", correct_evidence_quote=self.data["source_text"])
        self.condition["value"] = {"end": "2027-03-11"}
        with self.assertRaises(ValueError):
            build_candidate(**self.data)
        self.review["error_type"] = "DEADLINE_DATE_MISMATCH"
        self.assertEqual(build_candidate(**self.data)["error_type"], "DEADLINE_DATE_MISMATCH")

    def compare(self, corrected_quote=None, invented=False):
        memory = build_candidate(**self.data)
        rows = []
        for key, deadline, quote in (("A", None, self.quote),
                                     ("B", None, "접수 일정은 아직 미정입니다."),
                                     ("C", "2027-03-24 15:00", "신청 마감: 2027. 3. 24. 15:00")):
            rows.append(dict(id=key, source_id=self.data["source_id"], condition_type="period",
                             source_text=quote, answer_deadline=deadline, answer_evidence=quote))
        rows[0]["review_id"] = memory["source_review_id"]

        def extract(text, instruction):
            if text == rows[2]["source_text"]:
                return {"application_deadline": rows[2]["answer_deadline"], "evidence": text}
            evidence = "" if not instruction else (corrected_quote if corrected_quote is not None else text)
            value = "2027-03-24" if invented and instruction else None
            return {"application_deadline": value, "evidence": evidence}

        return validate_candidate(memory, rows, extract=extract)

    def test_two_evidence_repairs_keep_control_and_stay_simulated(self):
        result = self.compare()
        self.assertEqual(result["status"], "needs_review")
        self.assertFalse(result["validation"]["regression_passed"])
        self.assertEqual(result["validation"]["fixed"], ["A", "B"])
        self.assertEqual(result["validation"]["preserved"], ["C"])

    def test_nonempty_fabrication_is_not_a_repair(self):
        result = self.compare(corrected_quote="근거를 찾았습니다.")
        self.assertEqual(result["validation"]["fixed"], [])
        self.assertEqual(result["validation"]["unresolved"], ["A", "B"])

    def test_inventing_date_to_add_evidence_is_regression(self):
        result = self.compare(invented=True)
        self.assertEqual(result["validation"]["regressions"], ["A", "B"])


if __name__ == "__main__":
    unittest.main()
