"""API 키 없이 코드의 '확인 규칙'이 맞게 동작하는지 보는 시험. (AI를 부르지 않고 가짜 답을 넣는다)
실행:  python test_extract_offline.py
이 시험은 AI가 얼마나 정확한지가 아니라, AI가 틀리거나 지어냈을 때 코드가 잡아내는지를 확인한다.
"""
import json
import unittest

import extract_notice as en

SRC_AGE = "신청자격: 서울 거주 만 19세 이상 34세 이하 청년 (공고일 기준)\n신청기간: 2026. 5. 1. ~ 5. 20. 18:00까지\n"


def run(answer, src=SRC_AGE):
    en.call_llm = lambda system, user: json.dumps(answer, ensure_ascii=False)
    return en.extract(src)


GOOD_AGE = {"min": 19, "max": 34, "birth_year_min": None, "birth_year_max": None, "base_date": "notice_date",
            "evidence": "신청자격: 서울 거주 만 19세 이상 34세 이하 청년 (공고일 기준)"}
GOOD_REGION = {"unrestricted": False, "regions": ["서울특별시"], "basis_text": "거주", "evidence": "신청자격: 서울 거주 만 19세 이상 34세 이하 청년 (공고일 기준)"}


class Checks(unittest.TestCase):
    def test_good(self):
        r = run({"application_deadline": "2026-05-20 18:00", "evidence": "신청기간: 2026. 5. 1. ~ 5. 20. 18:00까지",
                 "age": GOOD_AGE, "residence": GOOD_REGION})
        self.assertEqual(r["age"]["status"], "candidate")
        self.assertEqual(r["age"]["value"]["min"], 19)
        self.assertEqual(r["residence"]["status"], "candidate")
        self.assertEqual(r["age"]["value"], {"min": 19, "max": 34})
        self.assertEqual(r["residence"]["value"], {"region": "서울특별시", "districts": None})

    def test_not_found_is_null_and_needs_review(self):
        r = run({"application_deadline": None, "evidence": "", "age": None, "residence": None})
        for k in ("age", "residence"):
            self.assertIsNone(r[k]["value"])
            self.assertEqual(r[k]["status"], "needs_review")
            self.assertTrue(r[k]["review_reason"])

    def test_fabricated_evidence(self):
        bad = dict(GOOD_AGE, evidence="만 19세 이상 34세 이하만 신청할 수 있습니다")
        r = run({"application_deadline": None, "evidence": "", "age": bad, "residence": None})
        self.assertEqual(r["age"]["status"], "needs_review")
        self.assertIn("원문에 없음", r["age"]["review_reason"])

    def test_number_not_in_evidence(self):
        bad = dict(GOOD_AGE, min=20)          # 근거 문장에는 19라고 적혀 있다
        r = run({"application_deadline": None, "evidence": "", "age": bad, "residence": None})
        self.assertEqual(r["age"]["status"], "needs_review")
        self.assertIn("맞지 않음", r["age"]["review_reason"])

    def test_unrestricted(self):
        src = "연령 제한 없음, 거주지 제한 없음\n"
        a = {"unrestricted": True, "min": None, "max": None, "evidence": "연령 제한 없음, 거주지 제한 없음"}
        r_ = {"unrestricted": True, "regions": [], "evidence": "연령 제한 없음, 거주지 제한 없음"}
        r = run({"application_deadline": None, "evidence": "", "age": a, "residence": r_}, src)
        self.assertEqual(r["age"]["value"], {"unrestricted": True})
        self.assertEqual(r["residence"]["value"], {"unrestricted": True})
        self.assertEqual(r["age"]["status"], "candidate")

    def test_work_location_mixed_is_not_a_single_value(self):
        src = "서울시에 거주하거나 서울 소재 직장에 다니는 청년\n"
        reg = {"regions": ["서울특별시"], "basis_text": "거주 또는 서울 소재 직장", "evidence": "서울시에 거주하거나 서울 소재 직장에 다니는 청년"}
        r = run({"application_deadline": None, "evidence": "", "age": None, "residence": reg}, src)
        self.assertIsNone(r["residence"]["value"])
        self.assertTrue(r["residence"]["evidence"])

    def test_lifestyle_area_phrase_in_evidence_is_not_a_single_value(self):
        src = "신청자격 : 서울시 19~39세 청년(직장, 학교 등 생활권자 포함)\n"
        ev = "신청자격 : 서울시 19~39세 청년(직장, 학교 등 생활권자 포함)"
        reg = {"regions": ["서울특별시"], "basis_text": "거주", "evidence": ev}     # AI가 basis_text를 '거주'라고만 적어도
        r = run({"application_deadline": None, "evidence": "", "age": None, "residence": reg}, src)
        self.assertIsNone(r["residence"]["value"])
        self.assertEqual(r["residence"]["evidence"], ev)

    def test_output_is_readable_by_team_runner(self):
        """팀 실행기 runner.py의 모양 검사(value_shape_ok)를 같은 규칙으로 흉내 내서, 우리 출력이 통과하는지 본다."""
        r = run({"application_deadline": None, "evidence": "", "age": GOOD_AGE, "residence": GOOD_REGION})
        v = r["age"]["value"]
        self.assertTrue(all(x is None or type(x) is int for x in (v["min"], v["max"])))
        self.assertEqual(set(v), {"min", "max"})
        self.assertEqual(set(r["residence"]["value"]), {"region", "districts"})

    def test_min_greater_than_max(self):
        r = run({"application_deadline": None, "evidence": "", "age": dict(GOOD_AGE, min=40), "residence": None})
        self.assertIsNone(r["age"]["value"])
        self.assertEqual(r["age"]["status"], "needs_review")

    def test_non_integer_age(self):
        r = run({"application_deadline": None, "evidence": "", "age": dict(GOOD_AGE, min="십구"), "residence": None})
        self.assertIsNone(r["age"]["value"])

    def test_birth_year_only_is_not_converted(self):
        src = "신청 자격: 1990. 1. 1. 이후 출생한 부산광역시 거주 청년\n"
        age = {"min": None, "max": None, "birth_year_min": 1990, "birth_year_max": None, "base_date": None,
               "evidence": "신청 자격: 1990. 1. 1. 이후 출생한 부산광역시 거주 청년"}
        r = run({"application_deadline": None, "evidence": "", "age": age, "residence": None}, src)
        self.assertEqual(r["age"]["status"], "needs_review")
        self.assertIsNone(r["age"]["value"])
        self.assertIn("출생연도", r["age"]["review_reason"])

    def test_missing_base_date_is_noted_but_candidate(self):
        r = run({"application_deadline": None, "evidence": "", "age": dict(GOOD_AGE, base_date=None), "residence": None})
        self.assertEqual(r["age"]["status"], "candidate")
        self.assertEqual(r["age"]["review_reason"], "원문에 기준일 표현 없음")

    def test_unknown_base_date_value_is_dropped(self):
        r = run({"application_deadline": None, "evidence": "", "age": dict(GOOD_AGE, base_date="올해 말"), "residence": None})
        self.assertIsNone(r["age"]["base_date"])

    def test_region_wrong_sido(self):
        bad = dict(GOOD_REGION, regions=["부산광역시"])
        r = run({"application_deadline": None, "evidence": "", "age": None, "residence": bad})
        self.assertEqual(r["residence"]["status"], "needs_review")
        self.assertIsNone(r["residence"]["value"])
        self.assertIn("맞지 않음", r["residence"]["review_reason"])

    def test_region_unknown_name(self):
        bad = dict(GOOD_REGION, regions=["화성특별시"])
        r = run({"application_deadline": None, "evidence": "", "age": None, "residence": bad})
        self.assertEqual(r["residence"]["status"], "needs_review")
        self.assertIn("확인할 수 없음", r["residence"]["review_reason"])

    def test_region_with_district(self):
        src = "자격: 서울특별시 성북구 거주 어르신\n"
        reg = {"regions": ["서울특별시 성북구"], "basis_text": "거주", "evidence": "자격: 서울특별시 성북구 거주 어르신"}
        ok = run({"application_deadline": None, "evidence": "", "age": None, "residence": reg}, src)["residence"]
        self.assertEqual((ok["status"], ok["value"]), ("candidate", {"region": "서울특별시", "districts": ["성북구"]}))
        reg2 = dict(reg, regions=["서울특별시 강북구"])
        self.assertEqual(run({"application_deadline": None, "evidence": "", "age": None, "residence": reg2}, src)["residence"]["status"], "needs_review")

    def test_multiple_regions(self):
        src = "자격: 서울특별시 또는 경기도에 주민등록을 둔 청년\n"
        reg = {"regions": ["서울특별시", "경기도"], "basis_text": "주민등록", "evidence": "자격: 서울특별시 또는 경기도에 주민등록을 둔 청년"}
        r = run({"application_deadline": None, "evidence": "", "age": None, "residence": reg}, src)
        self.assertIsNone(r["residence"]["value"])            # 약속: 여러 시·도는 값 null + 근거 문장만 남김
        self.assertEqual(r["residence"]["evidence"], reg["evidence"])
        self.assertEqual(r["residence"]["status"], "needs_review")

    def test_empty_text_does_not_call_ai(self):
        def boom(*a):
            raise AssertionError("AI를 부르면 안 됨")
        en.call_llm = boom
        r = en.extract("   \n")
        self.assertIsNone(r["application_deadline"])
        self.assertEqual(r["age"]["review_reason"], "본문이 비어 있음")

    def test_fenced_json_and_instruction_goes_to_system(self):
        seen = {}
        def fake(system, user):
            seen["system"] = system
            return "```json\n" + json.dumps({"application_deadline": None, "evidence": "", "age": None, "residence": None}) + "\n```"
        en.call_llm = fake
        en.extract(SRC_AGE, "시험 지침")
        self.assertIn("시험 지침", seen["system"])
        en.extract(SRC_AGE)
        self.assertNotIn("시험 지침", seen["system"])

    def test_midnight_rule_is_in_prompt(self):
        self.assertIn("다음 날 00:00", en.BASE_PROMPT)


if __name__ == "__main__":
    unittest.main(verbosity=1)
