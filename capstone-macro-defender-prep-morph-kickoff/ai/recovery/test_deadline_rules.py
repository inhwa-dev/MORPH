"""외부 API와 DB 없이 기간 검토 및 재분석 판정을 확인한다."""
import unittest

from deadline_rules import normalize_deadline
from select_correction import classify_deadline_error
from verify_reanalysis import verify_deadline


class DeadlineRulesTest(unittest.TestCase):
    day = "2026-03-13"
    at_four = {"end": "2026-03-13 16:00"}

    def test_date_before_time(self):
        for wrong in ("2026-03-14 17:00", {"end": "2026-03-14"}):
            self.assertEqual(classify_deadline_error(self.at_four, wrong),
                             "DEADLINE_DATE_MISMATCH")

    def test_missing_deadline(self):
        for empty in (None, "", {"end": None}):
            self.assertEqual(classify_deadline_error(self.at_four, empty),
                             "DEADLINE_MISSING")

    def test_missing_time(self):
        self.assertEqual(classify_deadline_error(self.at_four, {"end": self.day}),
                         "DEADLINE_TIME_MISSING")

    def test_wrong_time(self):
        self.assertEqual(classify_deadline_error(self.at_four, "2026-03-13 23:59"),
                         "DEADLINE_TIME_MISMATCH")

    def test_invented_time(self):
        self.assertEqual(classify_deadline_error({"end": self.day}, self.at_four),
                         "DEADLINE_TIME_MISMATCH")

    def test_same_value(self):
        self.assertIsNone(classify_deadline_error(self.day, {"end": self.day}))
        self.assertEqual(verify_deadline(self.at_four, "2026-03-13 16:00"), "마감 일시 일치")
        self.assertEqual(verify_deadline(self.day, {"end": self.day}), "마감 날짜 일치 (시각 미명시)")

    def test_unknown_answer_needs_review(self):
        self.assertIsNone(classify_deadline_error(None, self.day))
        self.assertIn("확인 필요", verify_deadline(None, None))

    def test_bad_input_is_not_a_missing_deadline(self):
        for bad in ({}, 3, "2026-02-29", "2026-03-13 24:00", "3월 13일", "2026-03-13 9:00"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    normalize_deadline(bad)
                self.assertIsNone(classify_deadline_error(self.day, bad))
                self.assertIn("확인 필요", verify_deadline(self.day, bad))


if __name__ == "__main__":
    unittest.main()
