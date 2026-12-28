"""검토 → 후보 생성 → Runner 지침 선택. 모델이나 저장 서버는 사용하지 않는다."""
import unittest

from generate_correction import build_candidate, demo_input
from select_correction import select_verified_memories


class CandidateTest(unittest.TestCase):
    def setUp(self):
        self.data = demo_input()
        self.review = self.data["review"]
        self.condition = self.data["condition"]

    def test_four_rules(self):
        self.review["correct_value"] = {"end": "2026-11-28 18:00"}
        for value, code in (
            (None, "DEADLINE_MISSING"),
            ({"end": "2026-11-27"}, "DEADLINE_DATE_MISMATCH"),
            ({"end": "2026-11-28"}, "DEADLINE_TIME_MISSING"),
            ("2026-11-28 17:00", "DEADLINE_TIME_MISMATCH"),
        ):
            with self.subTest(code=code):
                self.review["error_type"] = code
                self.condition["value"] = value
                memory = build_candidate(**self.data)
                self.assertEqual(memory["error_type"], code)
                self.assertEqual(memory["status"], "candidate")
                self.assertEqual(memory["source_review_id"], self.data["review_id"])
                self.assertTrue(memory["instruction"].strip())
                self.assertNotIn("2026-11-28", memory["instruction"])

    def test_review_text_not_used_as_prompt(self):
        self.review["reason"] = "임의의 검토 문장"
        self.assertNotIn(self.review["reason"], build_candidate(**self.data)["instruction"])

    def test_ignore_unconfirmed_or_correct(self):
        for verdict, status in (("wrong", "needs_review"), ("correct", "verified")):
            self.review.update(verdict=verdict, result_status=status)
            self.assertIsNone(build_candidate(**self.data))

    def test_no_answer_or_no_error(self):
        for value in (None, {"end": None}, "2026-11-28 23:59"):
            self.review["correct_value"] = value
            self.assertIsNone(build_candidate(**self.data))

    def test_invalid_values_are_not_learned(self):
        for value in ("2026-02-30", "2026-11-28 28:00", {"start": "2026-11-01"}):
            self.condition["value"] = value
            with self.assertRaises(ValueError):
                build_candidate(**self.data)

    def test_wrong_condition(self):
        self.condition["condition_id"] += 1
        with self.assertRaises(ValueError):
            build_candidate(**self.data)

    def test_no_other_fields(self):
        self.condition["type"] = "age"
        self.assertIsNone(build_candidate(**self.data))

    def test_missing_input_key_is_not_null(self):
        del self.condition["value"]
        with self.assertRaises(ValueError):
            build_candidate(**self.data)

    def test_declared_error_conflicts(self):
        self.review["error_type"] = "DEADLINE_DATE_MISMATCH"
        with self.assertRaises(ValueError):
            build_candidate(**self.data)

    def test_positive_identifiers(self):
        for key in ("version", "review_id", "source_id"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                build_candidate(**{**self.data, key: 0})

    def test_runner_scope_and_status(self):
        memory = build_candidate(**self.data)
        context = {"source_id": self.data["source_id"], "condition_type": "period"}
        field = "application_deadline"
        self.assertEqual(select_verified_memories([memory], field, context), [])
        # 실제 상태 변경 없이 검증됐다고 가정한 복사본으로 적용 범위만 검사한다.
        verified = dict(memory, status="verified")
        self.assertEqual(len(select_verified_memories([verified], field, context)), 1)
        for change in ({"source_id": 999}, {"condition_type": "age"}):
            self.assertEqual(select_verified_memories([verified], field, {**context, **change}), [])

    def test_stable_key_for_next_version(self):
        first = build_candidate(**self.data)
        self.data["version"] = 2
        second = build_candidate(**self.data)
        self.assertEqual(first["memory_key"], second["memory_key"])
        self.assertEqual(second["version"], 2)


if __name__ == "__main__":
    unittest.main()
