from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from morph_collector.config import CollectorConfig
from morph_collector.http_client import PoliteHttpClient, RequestPolicyError
from morph_collector.main import parse_args, run_collection
from morph_collector.models import RobotsCheckResult
from morph_collector.sources.base import ListParseError
from morph_collector.sources.gh_apply import (
    GH_PURCHASE_RENT_BOARD_CODE,
    GH_RENT_HOUSE_BOARD_CODE,
    GhPurchaseRentAdapter,
    GhRentHouseAdapter,
    is_correction_notice_title,
    parse_detail_html as parse_gh_detail_html,
    parse_list_html as parse_gh_list_html,
)
from morph_collector.sources.registry import get_adapter, list_sources
from morph_collector.sources.seoul_campustown import (
    SeoulCampustownAdapter,
    parse_detail_html as parse_ct_detail_html,
    parse_list_html as parse_ct_list_html,
)

SAMPLE_CT_LIST_HTML = """
<div class="board_list">
  <table>
    <tbody>
      <tr>
        <td class="num">1423</td>
        <td class="category"> 일반안내 </td>
        <td class="title">
          <div></div>
          <a href="/site/main/board/university_news/3420?cp=1&amp;sortOrder=BA_REGDATE&amp;bcId=university_news">시스템 점검 안내</a>
        </td>
        <td class="date"> 2026-12-20 </td>
      </tr>
      <tr>
        <td class="num">1422</td>
        <td class="category"> 창업경진대회 </td>
        <td class="title">
          <div></div>
          <a href="/site/main/board/university_news/3418?cp=1&amp;sortOrder=BA_REGDATE&amp;bcId=university_news">[신규모집] 2027년 가상대학교 캠퍼스타운 청년 창업 입주기업 모집</a>
        </td>
        <td class="date"> 2026-12-18 </td>
      </tr>
      <tr>
        <td class="num">1421</td>
        <td class="category"> 교육·특강 </td>
        <td class="title">
          <div></div>
          <a href="/site/main/board/university_news/3415?cp=1&amp;bcId=university_news">2027년 가상여대 캠퍼스타운 청년 AI 창업 교육 참여자 모집</a>
        </td>
        <td class="date"> 2026-12-15 </td>
      </tr>
    </tbody>
  </table>
</div>
"""

SAMPLE_CT_DETAIL_HTML = """
<section class="container">
  <div class="board_detail_wrap">
    <div class="board_detail_top">
      <div class="detail_title">
        <h3>[신규모집] 2027년 가상대학교 캠퍼스타운 청년 창업 입주기업 모집</h3>
      </div>
      <div class="detail_sub">
        <ul>
          <li>등록일 : 2026-12-18</li>
          <li>조회수 : 123</li>
        </ul>
      </div>
    </div>
    <div class="board_detail_cont">
      <p><img alt="모집 포스터" src="/site/main/file/download/uu/img0001 " /></p>
      <p>서울 소재 대학 청년 예비창업자 및 3년 이내 초기 창업팀을 모집합니다.</p>
      <p>접수 마감: 2027-01-14 17:00</p>
    </div>
    <div class="board_detail_file">
      <ul>
        <li>
          <a href="/site/main/file/download/uu/file0001" title="다운로드" class="file_download">
            <strong>2027년 가상대 캠퍼스타운 창업모집 신청서.hwpx</strong> (95.0KB)
          </a>
        </li>
        <li>
          <a href="/site/main/file/download/uu/file0002" title="다운로드" class="file_download">
            <strong>2027년 가상대 캠퍼스타운 창업모집 공고문.pdf</strong> (1.1MB)
          </a>
        </li>
      </ul>
    </div>
  </div>
</section>
"""

# Note: intentionally includes GH's real-world unclosed <td> markup quirk
SAMPLE_GH_RENT_LIST_HTML = """
<div id="sub_content">
  <table>
    <thead>
      <tr>
        <th scope="col">번호</th><th scope="col">유형</th><th scope="col">공고명</th>
        <th scope="col">지역</th><th scope="col">첨부</th><th scope="col">게시일</th>
        <th scope="col">마감일</th><th scope="col">상태</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td>1</td>
        <td> 장기전세 </td>
        <td>
          <a href="#a" class="text_cut" data-previewYn="0" data-pbancNo="931" data-pbancKndCd="01" data-bizTyNm="장기전세">
            [정정공고] 가상지구 장기전세주택 예비입주자 모집공고
          </a>
        </td>
        <td> 경기도
        <td> <img src="/images/sub/pdf.png" alt="pdf파일"> </td>
        <td> 2026-12-11 </td>
        <td> 2026-12-20
        <td> 접수마감
      </tr>
      <tr>
        <td>2</td>
        <td> 행복주택 </td>
        <td>
          <a href="#a" class="text_cut" data-previewYn="0" data-pbancNo="844" data-pbancKndCd="01" data-bizTyNm="행복주택">
            가상역 청년·대학생 경기행복주택 입주자 모집공고
          </a>
        </td>
        <td> 경기도
        <td> <img src="/images/sub/hwp.png" alt="hwp파일"> <img src="/images/sub/pdf.png" alt="pdf파일"> </td>
        <td> 2026-11-25 </td>
        <td> 2026-12-05
        <td> 접수중
      </tr>
      <tr>
        <td>3</td>
        <td> 매입임대 </td>
        <td>
          <a href="#a" class="text_cut" data-previewYn="0" data-pbancNo="855" data-pbancKndCd="01" data-bizTyNm="매입임대">
            2026년 2차 청년 매입임대주택 입주자 모집공고
          </a>
        </td>
        <td> 경기도
        <td> <img src="/images/sub/pdf.png" alt="pdf파일"> </td>
        <td> 2026-11-27 </td>
        <td> 2026-12-11
        <td> 접수중
      </tr>
    </tbody>
  </table>
</div>
"""

SAMPLE_GH_DETAIL_HTML = """
<h3 class="sub_title"><span>청약공고</span></h3>
<div class="sub_textbox mt30">
  <h5 class="subcont_title">상세정보</h5>
  <table>
    <caption>청약공고 상세정보</caption>
    <tbody>
      <tr>
        <th scope="row">공고명</th>
        <td colspan="3" class="txt_l"><b>2026년 2차 청년 매입임대주택 입주자 모집공고</b></td>
      </tr>
      <tr>
        <th scope="row">공고상태</th><td class="txt_l">접수중</td>
        <th scope="row">유형</th><td class="txt_l">매입임대</td>
      </tr>
      <tr>
        <th scope="row">공고일</th><td colspan="3" class="txt_l">2026.11.27</td>
      </tr>
      <tr>
        <th scope="row">공고문</th>
        <td colspan="3" class="txt_l">
          <p>
            <a href="https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855&amp;atchFileSn=1798539&amp;atchFileDtlSn=1&amp;mode=1&amp;v=20261125144101">
              붙임1. 청년매입임대 입주자 모집공고문.hwp (1409024 Byte)
              <img src="/images/sub/hwp.png" alt="hwp 파일" class="file_ic">
            </a>
            <a href="https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855&amp;atchFileSn=1798539&amp;atchFileDtlSn=1&amp;mode=1&amp;v=20261125144101">
              <img src="/images/common/btn_atch_download.png" alt="첨부파일 다운로드 버튼">
            </a>
            <a href="https://apply.gh.or.kr/baoview/view/preview1" target="_blank">
              <img src="/images/common/btn_atch_preview.png" alt="미리보기">
            </a>
          </p>
          <p>
            <a href="https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855&amp;atchFileSn=1798539&amp;atchFileDtlSn=2&amp;mode=1&amp;v=20261125144101">
              붙임1. 청년매입임대 입주자 모집공고문.pdf (328488 Byte)
              <img src="/images/sub/pdf.png" alt="pdf 파일" class="file_ic">
            </a>
            <a href="https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855&amp;atchFileSn=1798539&amp;atchFileDtlSn=2&amp;mode=1&amp;v=20261125144101">
              <img src="/images/common/btn_atch_download.png" alt="첨부파일 다운로드 버튼">
            </a>
          </p>
        </td>
      </tr>
    </tbody>
  </table>
  <h5 class="subcont_title">접수처 정보</h5>
  <table class="view_tbl">
    <caption>접수처 정보</caption>
    <tbody>
      <tr>
        <th scope="row">소재지</th>
        <td colspan="3">경기도 수원시 영통구 가상로 100 <button type="button">지도보기</button></td>
      </tr>
      <tr>
        <th scope="row">전화번호</th><td>031-000-0000</td>
        <th scope="row">접수처 운영기간</th><td>2026-12-01 ~ 2026-12-11</td>
      </tr>
    </tbody>
  </table>
  <h5 class="subcont_title">안내사항</h5>
  <div class="bg_box">
    <span>청년(만 19세~39세) 무주택 미혼자를 대상으로 경기도 매입임대주택 입주자를 모집합니다.</span>
  </div>
  <div class="ltab_content">
    <div id="img1tab1">
      <img src="https://apply-cdn.gh.or.kr/sb/sr/sr7155/selectAtchImage.do?atchFileSn=1001" alt="단지 배치도">
    </div>
  </div>
</div>
"""


class _FakeResp:
    def __init__(
        self,
        status_code: int,
        text: str = "",
        *,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
    ) -> None:
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}
        self._content = content if content is not None else text.encode("utf-8")
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"

    def iter_content(self, chunk_size: int = 65536):
        yield self._content

    def close(self) -> None:
        pass


class _SpyClient:
    def __init__(self) -> None:
        self.robots_calls: list[str] = []
        self.get_calls: list[str] = []

    def check_robots(self, target_url: str) -> RobotsCheckResult:
        self.robots_calls.append(target_url)
        return RobotsCheckResult(
            checked_at=datetime.now(timezone.utc),
            status="allowed",
            http_status=200,
            robots_url=target_url,
        )

    def get_text(self, url: str, *, referer: str | None = None) -> str:
        self.get_calls.append(url)
        return ""

    def close(self) -> None:
        pass


def _make_config(tmp_path: Path) -> CollectorConfig:
    return CollectorConfig(
        db_host="127.0.0.1",
        db_port=5433,
        db_name="morph",
        db_user="morph",
        db_password="morph-local-dev",
        storage_dir=tmp_path,
        user_agent="MORPH-Test/1.0",
        request_delay_sec=0.0,
    )


def test_registry_includes_candidate_sites_as_default_inactive(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sources = list_sources()
    assert "seoul_campustown" in sources
    assert "gh_purchase_rent" in sources
    assert "gh_rent_house" in sources

    ct = get_adapter("seoul_campustown")
    assert ct.source_info.default_active is False
    assert ct.source_info.terms_status == "site_policy_silent"

    gh_p = get_adapter("gh_purchase_rent")
    assert gh_p.source_info.default_active is False
    assert gh_p.source_info.terms_status == "unverified"
    assert set(gh_p.source_info.effective_allowed_origins()) == {
        "https://apply.gh.or.kr",
        "https://apply-cdn.gh.or.kr",
    }

    gh_r = get_adapter("gh_rent_house")
    assert gh_r.source_info.default_active is False
    assert gh_r.source_info.terms_status == "unverified"

    rc = run_collection(_make_config(tmp_path), parse_args(["--list-sources"]))
    assert rc == 0
    listed = {item["source_key"]: item for item in json.loads(capsys.readouterr().out)}
    assert listed["seoul_campustown"]["default_active"] is False
    assert listed["gh_purchase_rent"]["default_active"] is False
    assert listed["gh_rent_house"]["default_active"] is False


def test_candidate_sites_blocked_by_default_with_zero_http_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", lambda *a, **kw: None)

    for key in ("seoul_campustown", "gh_purchase_rent", "gh_rent_house"):
        spy1 = _SpyClient()
        # Reviewed campus source is still inactive; the other sources await terms review.
        rc1 = run_collection(
            _make_config(tmp_path),
            parse_args(["--source", key, "--limit", "1", "--dry-run"]),
            client=spy1,
        )
        assert rc1 == (4 if key == "seoul_campustown" else 3)
        assert spy1.robots_calls == []
        assert spy1.get_calls == []

        # A terms review does not activate a candidate source.
        spy2 = _SpyClient()
        rc2 = run_collection(
            _make_config(tmp_path),
            parse_args(["--source", key, "--limit", "1", "--terms-no-prohibition", "--dry-run"]),
            client=spy2,
        )
        assert rc2 == 4
        assert spy2.robots_calls == []
        assert spy2.get_calls == []


def test_seoul_campustown_list_and_detail_parsing() -> None:
    items = parse_ct_list_html(SAMPLE_CT_LIST_HTML)
    # Youth startup/education notices prioritized ahead of generic notice
    assert [it.original_no for it in items] == ["3418", "3415", "3420"]
    assert items[0].posted_raw == "2026-12-18"
    assert items[0].detail_url == "https://campustown.seoul.go.kr/site/main/board/university_news/3418"

    # Empty board vs broken structure
    assert parse_ct_list_html("<table><tr><th>제목</th><th>등록일</th></tr><tr><td colspan='2'>등록된 게시물이 없습니다.</td></tr></table>") == []
    with pytest.raises(ListParseError):
        parse_ct_list_html("<html><body>점검 중</body></html>")

    cand = parse_ct_detail_html(SAMPLE_CT_DETAIL_HTML, "3418", items[0].detail_url)
    assert cand.original_no == "3418"
    assert cand.compare_key == "baId=3418"
    assert cand.posted_raw == "2026-12-18"
    assert cand.posted_date == date(2026, 12, 18)
    assert cand.posted_time is None
    assert "접수 마감: 2027-01-14 17:00" in cand.body_text

    files = [a for a in cand.attachments if a.kind == "file"]
    images = [a for a in cand.attachments if a.kind == "image"]
    assert len(files) == 2
    assert files[0].original_name == "2027년 가상대 캠퍼스타운 창업모집 신청서.hwpx"
    assert files[0].file_ext == "hwpx"
    assert files[1].original_name == "2027년 가상대 캠퍼스타운 창업모집 공고문.pdf"
    assert files[1].file_ext == "pdf"
    assert len(images) == 1
    assert images[0].source_url == "https://campustown.seoul.go.kr/site/main/file/download/uu/img0001"
    assert images[0].position == 1

    # View count change does not change content_hash
    noisy_html = SAMPLE_CT_DETAIL_HTML.replace("조회수 : 123", "조회수 : 9999")
    cand2 = parse_ct_detail_html(noisy_html, "3418", items[0].detail_url)
    assert cand.content_hash == cand2.content_hash


def test_gh_list_youth_priority_detail_parsing_and_correction_identity() -> None:
    items = parse_gh_list_html(SAMPLE_GH_RENT_LIST_HTML, board_code=GH_RENT_HOUSE_BOARD_CODE)
    # Youth 행복주택 (844) and 청년 매입임대 (855) prioritized ahead of 일반 장기전세 (931)
    assert [it.original_no for it in items] == ["844", "855", "931"]
    assert items[0].posted_raw == "2026-11-25"
    assert items[0].has_attachment_hint is True
    assert items[0].detail_url == (
        "https://apply.gh.or.kr/sb/sr/sr7150/selectPbancDetailView.do?pbancNo=844&pbancKndCd=01"
    )

    assert parse_gh_list_html(
        "<table><tr><th>공고명</th><th>게시일</th></tr><tr><td colspan='2'>조회된 데이터가 없습니다.</td></tr></table>",
        board_code=GH_PURCHASE_RENT_BOARD_CODE,
    ) == []
    with pytest.raises(ListParseError):
        parse_gh_list_html("<html><body>점검 안내</body></html>", board_code=GH_PURCHASE_RENT_BOARD_CODE)

    detail_url = GhPurchaseRentAdapter().build_detail_url("855:01")
    cand = parse_gh_detail_html(SAMPLE_GH_DETAIL_HTML, "855:01", detail_url)
    assert cand.original_no == "855"
    assert cand.compare_key == "pbancNo=855"
    assert cand.posted_raw == "2026.11.27"
    assert cand.posted_date == date(2026, 11, 27)
    assert cand.posted_time is None
    assert "유형: 매입임대" in cand.body_text
    assert "청년(만 19세~39세)" in cand.body_text
    assert "지도보기" not in cand.body_text

    # Duplicate download icon links and preview links are deduplicated/skipped; Byte suffix stripped
    files = [a for a in cand.attachments if a.kind == "file"]
    images = [a for a in cand.attachments if a.kind == "image"]
    assert len(files) == 2
    assert files[0].original_name == "붙임1. 청년매입임대 입주자 모집공고문.hwp"
    assert files[0].file_ext == "hwp"
    assert files[1].original_name == "붙임1. 청년매입임대 입주자 모집공고문.pdf"
    assert files[1].file_ext == "pdf"
    assert len(images) == 1
    assert images[0].position == 1
    assert images[0].original_name == "단지 배치도"
    assert images[0].file_ext is None

    # Correction distinction:
    # 1) Same pbancNo with pbancKndCd flipped 01 -> 02 keeps the SAME original_no/compare_key (in-place edit -> v2)
    in_place_html = SAMPLE_GH_DETAIL_HTML.replace(
        "2026년 2차 청년 매입임대주택 입주자 모집공고",
        "[정정공고] 2026년 2차 청년 매입임대주택 입주자 모집공고",
    )
    cand_in_place = parse_gh_detail_html(
        in_place_html, "855:02", GhPurchaseRentAdapter().build_detail_url("855:02")
    )
    assert cand_in_place.original_no == cand.original_no == "855"
    assert cand_in_place.compare_key == cand.compare_key == "pbancNo=855"
    assert cand_in_place.content_hash != cand.content_hash
    assert is_correction_notice_title(cand_in_place.title) is True

    # 2) Separate correction post with new pbancNo=960 produces a DIFFERENT original_no/compare_key (separate notice!)
    cand_separate = parse_gh_detail_html(
        in_place_html, "960:02", GhPurchaseRentAdapter().build_detail_url("960:02")
    )
    assert cand_separate.original_no == "960"
    assert cand_separate.compare_key == "pbancNo=960"
    assert cand_separate.original_no != cand.original_no
    assert cand_separate.compare_key != cand.compare_key


def test_campustown_and_gh_cdn_robots_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1) Seoul Campustown robots.txt: HTTP 200 "User-agent: *\n" (no Disallow) -> allowed
    ct_client = PoliteHttpClient(
        user_agent="MORPH-Test/1.0",
        max_retries=1,
        request_delay_sec=0.0,
        allowed_origins=SeoulCampustownAdapter().source_info.effective_allowed_origins(),
    )
    monkeypatch.setattr(
        ct_client._session,
        "get",
        lambda url, **kw: _FakeResp(
            200, "User-agent: *\n", headers={"Content-Type": "text/plain;charset=UTF-8"}
        ),
    )
    try:
        res = ct_client.check_robots("https://campustown.seoul.go.kr/site/main/board/university_news/list")
        assert res.status == "allowed"
        assert res.db_robots_pair[1] is True
    finally:
        ct_client.close()

    # 2) GH CDN robots.txt redirects 302 -> https://apply.gh.or.kr/robots.txt (200 Allow: /*)
    gh_responses = {
        "https://apply-cdn.gh.or.kr/robots.txt": _FakeResp(
            302, headers={"Location": "https://apply.gh.or.kr/robots.txt"}
        ),
        "https://apply.gh.or.kr/robots.txt": _FakeResp(
            200, "User-agent: *\nAllow: /*\n", headers={"Content-Type": "text/plain"}
        ),
        "https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855": _FakeResp(
            200, content=b"%PDF-1.4 ok"
        ),
    }
    gh_client = PoliteHttpClient(
        user_agent="MORPH-Test/1.0",
        max_retries=1,
        request_delay_sec=0.0,
        allowed_origins=GhPurchaseRentAdapter().source_info.effective_allowed_origins(),
    )
    monkeypatch.setattr(gh_client._session, "get", lambda url, **kw: gh_responses[url])
    try:
        res_main = gh_client.check_robots(
            "https://apply.gh.or.kr/sb/sr/sr7155/selectPbancRentHouseList.do"
        )
        res_cdn = gh_client.check_robots(
            "https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855"
        )
        assert res_main.status == "allowed"
        assert res_cdn.status == "allowed"
        assert (
            gh_client.download_bytes(
                "https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855"
            )
            == b"%PDF-1.4 ok"
        )
        # Disallowed third-party origin is still blocked
        with pytest.raises(RequestPolicyError):
            gh_client.download_bytes("https://www.gh.or.kr/gh/index.do")
    finally:
        gh_client.close()
