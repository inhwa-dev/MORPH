"""저장 결과 비교 회귀 테스트. 모델이나 실제 백업을 사용하지 않는다."""
import json
import tempfile
import unittest
from pathlib import Path

from compare_deadline_runs import compare


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.run = self.base / "trial"
        self.before = self.base / "plain"
        self.after = self.run / "after"
        self.cases = self.run / "cases"
        self.ids = ["D08", "D11", "D12"]
        for folder in (self.before, self.after, self.cases, self.base / "dev" / "cases"):
            folder.mkdir(parents=True)
        rows = []
        for i in range(1, 13):
            key = f"D{i:02}"
            date = f"2027-10-{i:02}" if i <= 10 else None
            quote = f"{key} 마감: {date or '미정'}"
            rows.append(dict(id=key, answer_deadline=date, answer_evidence=quote))
            if key not in self.ids:
                continue
            for folder in (self.base / "dev" / "cases", self.cases):
                (folder / (key + ".txt")).write_text(quote, encoding="utf-8")
            result = dict(application_deadline=date, evidence=quote, model="test",
                          is_simulated=False, method="llm", sample_file=f"cases/{key}.txt")
            self.write(self.before / (key + ".json"),
                       dict(result, instruction_used=False, evidence=quote if date else ""))
            self.write(self.after / (key + ".json"), dict(result, instruction_used=True))
        self.write(self.base / "dev" / "answers.json", rows)

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value), encoding="utf-8-sig")

    def change(self, **fields):
        path = self.after / "D11.json"
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data.update(fields)
        self.write(path, data)

    def report(self):
        return compare(self.base, self.run, ids=self.ids)

    def test_same_denominator_and_explicit_null(self):
        result = self.report()
        self.assertEqual((result["total"], result["available"]), (3, 12))
        self.assertEqual(result["before"], {"deadline": 3, "full": 1})
        self.assertEqual(result["after"], {"deadline": 3, "full": 3})
        self.assertEqual(result["fixed"], ["D11", "D12"])
        self.assertEqual(result["preserved"], ["D08"])

    def test_no_silent_partial_run(self):
        with self.assertRaises(ValueError):
            compare(self.base, self.run)
        (self.after / "D08.json").unlink()
        with self.assertRaises(ValueError):
            self.report()

    def test_input_changed(self):
        (self.cases / "D08.txt").write_text("다른 공고", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.report()

    def test_cross_model_or_wrong_instruction(self):
        for fields in ({"model": "other"}, {"instruction_used": False},
                       {"is_simulated": True}, {"sample_file": "cases/D12.txt"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.change(model="test", instruction_used=True, is_simulated=False,
                            sample_file="cases/D11.txt")
                self.change(**fields)
                self.report()

    def test_missing_key_is_not_null(self):
        path = self.after / "D11.json"
        record = json.loads(path.read_text(encoding="utf-8-sig"))
        del record["application_deadline"]
        self.write(path, record)
        with self.assertRaises(ValueError):
            self.report()

    def test_invented_deadline_is_regression(self):
        self.change(application_deadline="2027-11-01")
        self.assertEqual(self.report()["regressions"], ["D11"])

    def test_unrelated_quote_is_unresolved(self):
        self.change(evidence="원문에 없는 문구")
        self.assertEqual(self.report()["unresolved"], ["D11"])

    def test_losing_valid_evidence_is_regression(self):
        path = self.after / "D08.json"
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        self.write(path, dict(data, evidence=""))
        self.assertEqual(self.report()["regressions"], ["D08"])

    def test_duplicate_ids(self):
        with self.assertRaises(ValueError):
            compare(self.base, self.run, ids=self.ids + ["D11"])

    def test_holdout_cannot_be_cherry_picked(self):
        (self.base / "dev").rename(self.base / "holdout")
        path = self.base / "holdout" / "answers.json"
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        for row in rows:
            row["id"] = "H" + row["id"][1:]
        self.write(path, rows)
        with self.assertRaisesRegex(ValueError, "12건 전체"):
            compare(self.base, self.run, split="holdout", ids=["H11"])


if __name__ == "__main__":
    unittest.main()
