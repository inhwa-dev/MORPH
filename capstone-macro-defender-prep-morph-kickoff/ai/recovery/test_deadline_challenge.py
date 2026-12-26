"""가상 공고와 정답표를 오프라인에서 검사한다. 모델 호출·DB 쓰기 없음."""
import json
import unittest
from collections import Counter
from pathlib import Path

from deadline_rules import normalize_deadline
from validate_correction import _check_answer

ROOT = Path(__file__).resolve().parent / "deadline_challenge"
SPLITS = {"dev": "D", "holdout": "H"}
TAGS = {"변경 공고", "기간 구분", "날짜만 명시", "시작 시각 구분", "대상별 마감", "확정 마감일 없음"}


def read_cases(split):
    directory = ROOT / split
    rows = json.loads((directory / "answers.json").read_text(encoding="utf-8-sig"))
    return [(row, (directory / "cases" / (row["id"] + ".txt")).read_text(
        encoding="utf-8-sig")) for row in rows]


class ChallengeTest(unittest.TestCase):
    def test_ids_and_files(self):
        for split, prefix in SPLITS.items():
            ids = [row["id"] for row, _ in read_cases(split)]
            self.assertEqual(sorted(ids), [f"{prefix}{n:02}" for n in range(1, 13)])
            self.assertEqual(sorted(p.stem for p in (ROOT / split / "cases").glob("*.txt")), sorted(ids))

    def test_disjoint_notices(self):
        texts = [" ".join(text.split()) for split in SPLITS for _, text in read_cases(split)]
        self.assertEqual(len(set(texts)), 24)

    def test_synthetic_only_and_no_labels_in_prompt(self):
        for split in SPLITS:
            for row, text in read_cases(split):
                self.assertIs(row["synthetic"], True)
                self.assertIsNone(row["source_url"])
                self.assertEqual(text.splitlines()[0], row["title"])
                for marker in ("answer_deadline", "answer_evidence", "DEADLINE_", "정답:", "교정 지침:"):
                    self.assertNotIn(marker, text)

    def test_balanced_splits(self):
        for split in SPLITS:
            rows = [row for row, _ in read_cases(split)]
            self.assertEqual(Counter(r["tag"] for r in rows), {tag: 2 for tag in TAGS})
            self.assertEqual(Counter(len(r["answer_deadline"] or "") for r in rows),
                             {10: 5, 16: 5, 0: 2})

    def test_reference_values_and_quotes(self):
        for split in SPLITS:
            for row, text in read_cases(split):
                with self.subTest(case=row["id"]):
                    value, quote = row["answer_deadline"], row["answer_evidence"]
                    self.assertEqual(normalize_deadline(value), value)
                    self.assertEqual(value is None, row["tag"] == "확정 마감일 없음")
                    self.assertTrue(quote.strip())
                    self.assertIn(quote, text)
                    reference = {"application_deadline": value, "evidence": quote}
                    self.assertEqual(_check_answer(reference, text, value, quote), (value, True, True))

    def test_wrong_time_or_missing_quote_does_not_pass(self):
        for split in SPLITS:
            for row, text in read_cases(split):
                value, quote = row["answer_deadline"], row["answer_evidence"]
                if value is None:
                    wrong = "2027-01-31"
                elif len(value) == 10:
                    wrong = value + " 23:59"
                else:
                    wrong = value[:10]
                _, ok, _ = _check_answer({"application_deadline": wrong, "evidence": quote},
                                         text, value, quote)
                self.assertFalse(ok)
                _, _, ok = _check_answer({"application_deadline": value, "evidence": ""},
                                         text, value, quote)
                self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
