/*
 * MORPH 사용자 화면 (프론트)
 *
 * - 서비스 백엔드(backend/service-api)가 있는 API는 실제로 부르고, 아직 없는 API는 예시 데이터로 대신한다.
 *     있음: GET /notices, GET /correction-memories, GET /correction-memories/{id}
 *     없음: GET /notices/{notice_id}/runs/latest, POST /runs, POST /reviews  (README의 "백엔드에 필요한 API" 참고)
 * - 이름은 docs/interface_rules.md 와 DB(V4 extraction_runs·extraction_conditions·condition_reviews, V5 correction_memories)를 따른다.
 * - 함수 이름은 interface_rules.md 의 startReading / renderNotice / submitReview 를 따른다.
 *
 * API 주소 정하기 (우선순위): 주소창 ?api=http://localhost:8080  →  아래 DEFAULT_API_BASE
 * ?api=off 를 붙이면 예시 데이터만 쓴다.
 */

const DEFAULT_API_BASE = null; // 예: "http://localhost:8080"

const API_BASE = (() => {
  const q = new URLSearchParams(location.search).get("api");
  if (q === "off") return null;
  return (q || DEFAULT_API_BASE || "").replace(/\/+$/, "") || null;
})();

/* ------------------------------------------------------------------ */
/* 예시 데이터 (모두 개발용 가상 공고)                                    */
/* 공고는 backend/service-api/dev/sample_notices.sql 과 같은 내용·같은 모양이다. */
/* ------------------------------------------------------------------ */

const MOCK_NOTICES = [
  {
    source_id: 1,
    notice_id: 1,
    notice_version_id: 2,
    version_no: 2,
    title: "2026년 청년 월세 한시 특별지원 2차 모집",
    agency: "서울특별시 (가상)",
    board_name: "청년 지원 공고 (가상)",
    posted_at: "2026-11-10T09:00:00+09:00",
    posted_raw: "2026.11.10 09:00",
    collected_at: "2026-11-13T03:00:00+09:00",
    url: "https://example.org/demo-board/001",
    documents: [
      {
        document_id: "body-2",
        document_type: "html",
        label: "본문",
        download_status: null,
        text:
          "2026년 청년 월세 한시 특별지원 2차 모집 공고\n\n" +
          "1. 지원 내용\n월 최대 20만 원, 최장 12개월 지원합니다.\n\n" +
          "2. 신청 대상\n신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다.\n\n" +
          "3. 신청 기간\n2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00\n\n" +
          "4. 소득 기준\n세부 소득 기준은 첨부파일을 확인하시기 바랍니다.",
      },
      {
        document_id: "att-1",
        document_type: "pdf",
        label: "첨부 · 소득기준표.pdf",
        download_status: "downloaded",
        text:
          "[2쪽] 소득 기준\n" +
          "청년가구 소득: 기준 중위소득 60% 이하\n" +
          "원가구 소득: 기준 중위소득 100% 이하\n" +
          "단, 국민기초생활보장 주거급여 수급자는 지원 대상에서 제외합니다.",
      },
    ],
  },
  {
    source_id: 1,
    notice_id: 2,
    notice_version_id: 3,
    version_no: 1,
    title: "2026년 서울 청년 자산형성 지원 신규 참여자 모집",
    agency: "서울특별시 (가상)",
    board_name: "청년 지원 공고 (가상)",
    posted_at: "2026-11-03",
    posted_raw: "2026-11-03",
    collected_at: "2026-11-04T03:00:00+09:00",
    url: "https://example.org/demo-board/002",
    documents: [
      {
        document_id: "body-3",
        document_type: "html",
        label: "본문",
        download_status: null,
        text:
          "서울 거주 만 18세 이상 34세 이하 근로 청년\n" +
          "신청 기간: 2026. 11. 3. ~ 2026. 11. 21.\n" +
          "| 유형 | 본인 저축 | 지원 금액 | 기간 |\n" +
          "| 확대형 | 15만 원 | 15만 원 | 3년 |",
      },
      {
        document_id: "att-2",
        document_type: "hwp",
        label: "첨부 · 모집공고문.hwp",
        download_status: "pending",
        text: null,
      },
    ],
  },
];

// 교정 지침 (V5 correction_memories 응답 모양)
const MOCK_MEMORIES = [
  {
    id: 1,
    memory_key: "memory-age-base-date-001",
    version: 1,
    status: "verified",
    error_type: "MISSING_BASE_DATE",
    field: "age",
    applies_when: "연령 조건을 추출할 때",
    instruction: "연령 조건을 읽을 때 해당 문장의 기준일 표현을 함께 찾아 근거에 포함한다.",
    scope: { source_ids: [1], document_types: ["html"], condition_types: ["age"], structure_type: "paragraph" },
    validation: { checked_case_ids: ["development-case-001"], regression_passed: true },
    source_review_id: null,
    created_at: "2026-11-14T10:00:00+09:00",
  },
  {
    id: 2,
    memory_key: "memory-income-exception-001",
    version: 1,
    status: "candidate",
    error_type: "MISSING_EXCEPTION",
    field: "income",
    applies_when: "첨부의 소득 기준을 추출할 때",
    instruction: "소득 기준 아래 '단,'으로 시작하는 제외 대상을 같은 조건의 예외로 함께 읽는다.",
    scope: { document_types: ["pdf"], condition_types: ["income"] },
    validation: null,
    source_review_id: null,
    created_at: "2026-11-15T10:00:00+09:00",
  },
];

/*
 * 읽기 실행 결과 (아직 API 없음 → 예시). 공고 원문 주소(url)로 찾는다.
 * 근거 문서는 "body"(본문) 또는 "att:파일이름"으로 적고, 불러올 때 실제 document_id로 바꾼다.
 * 그래서 예시 데이터로 볼 때도, 실제 DB에 넣은 가상 공고(id가 매번 바뀜)로 볼 때도 같은 결과가 붙는다.
 */
const MOCK_RUNS = {
  "https://example.org/demo-board/001": {
    before: {
      extraction_run_id: 101,
      status: "completed",
      applied_memory_ids: [],
      conditions: [
        { condition_id: 1001, type: "age", label: "나이", value: { min: 19, max: 34 }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "만 19세 이상 34세 이하입니다." }, status: "candidate" },
        { condition_id: 1002, type: "period", label: "신청 기간",
          value: { start: "2026-11-17T10:00:00+09:00", end: "2026-11-28T18:00:00+09:00" }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00" }, status: "verified" },
        { condition_id: 1003, type: "income", label: "소득",
          value: { youth_household: "중위 60% 이하", origin_household: "중위 100% 이하" }, base_date: null,
          evidence: { document_id: "att:소득기준표.pdf", page: 2, quote: "청년가구 소득: 기준 중위소득 60% 이하" }, status: "candidate" },
        { condition_id: 1004, type: "benefit", label: "지원 내용", value: { monthly: 200000, months: 12 }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "월 최대 20만 원, 최장 12개월 지원합니다." }, status: "verified" },
      ],
    },
    after: {
      extraction_run_id: 102,
      status: "completed",
      applied_memory_ids: [1, 2],
      conditions: [
        { condition_id: 1011, type: "age", label: "나이", value: { min: 19, max: 34 }, base_date: "notice_date",
          evidence: { document_id: "body", page: null, quote: "신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다." }, status: "verified" },
        { condition_id: 1012, type: "period", label: "신청 기간",
          value: { start: "2026-11-17T10:00:00+09:00", end: "2026-11-28T18:00:00+09:00" }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00" }, status: "verified" },
        { condition_id: 1013, type: "income", label: "소득",
          value: { youth_household: "중위 60% 이하", origin_household: "중위 100% 이하", exclude: "주거급여 수급자" }, base_date: null,
          evidence: { document_id: "att:소득기준표.pdf", page: 2, quote: "단, 국민기초생활보장 주거급여 수급자는 지원 대상에서 제외합니다." },
          status: "needs_review", review_reason: "적용한 교정 지침(memory-income-exception-001)이 아직 검증 전" },
        { condition_id: 1014, type: "benefit", label: "지원 내용", value: { monthly: 200000, months: 12 }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "월 최대 20만 원, 최장 12개월 지원합니다." }, status: "verified" },
      ],
    },
  },
  "https://example.org/demo-board/002": {
    before: {
      extraction_run_id: 103,
      status: "completed",
      applied_memory_ids: [],
      conditions: [
        { condition_id: 1021, type: "age", label: "나이", value: { min: 18, max: 34 }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "서울 거주 만 18세 이상 34세 이하 근로 청년" },
          status: "needs_review", review_reason: "원문에 기준일 표현 없음" },
        { condition_id: 1022, type: "period", label: "신청 기간", value: { start: "2026-11-03", end: "2026-11-21" }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "2026. 11. 3. ~ 2026. 11. 21." }, status: "verified" },
        { condition_id: 1023, type: "benefit", label: "적립 (확대형)", value: { self: 150000, city: 150000, years: 2 }, base_date: null,
          evidence: { document_id: "body", page: null, quote: "| 확대형 | 15만 원 | 15만 원 | 3년 |" },
          status: "needs_review", review_reason: "읽은 기간(2년)과 근거 문장(3년)이 다름" },
      ],
    },
    after: null,
  },
};

/*
 * 성능 평가 (아직 API·테이블 없음 → 예시 수치). 제안: GET /evaluations/latest
 * 교정에 쓴 공고를 다시 읽은 결과(correction_rerun)와 처음 보는 공고 평가(unseen)를 따로 담는다. (kickoff.md 2주 점검 기준)
 * 수치 관계: 맞은 수 + 오류 유형별 개수 = 조건 수, 조건 종류별 합 = 전체.
 */
const MOCK_EVALUATION = {
  evaluation_id: 1,
  label: "교정 기억 1차 적용 평가",
  created_at: "2026-12-15T18:00:00+09:00",
  memory_ids: [1],
  is_example: true,
  sets: [
    {
      set_type: "correction_rerun",
      notice_count: 10,
      condition_count: 38,
      before_correct: 27,
      after_correct: 33,
      by_condition_type: [
        { type: "age", total: 10, before_correct: 4, after_correct: 10 },
        { type: "income", total: 10, before_correct: 7, after_correct: 7 },
        { type: "period", total: 10, before_correct: 10, after_correct: 10 },
        { type: "benefit", total: 8, before_correct: 6, after_correct: 6 },
      ],
      errors_before: { MISSING_BASE_DATE: 6, MISSING_EXCEPTION: 3, WRONG_TABLE_VALUE: 2 },
      errors_after: { MISSING_EXCEPTION: 3, WRONG_TABLE_VALUE: 2 },
      regressions: [],
    },
    {
      set_type: "unseen",
      notice_count: 20,
      condition_count: 74,
      before_correct: 52,
      after_correct: 60,
      by_condition_type: [
        { type: "age", total: 20, before_correct: 9, after_correct: 17 },
        { type: "income", total: 18, before_correct: 13, after_correct: 13 },
        { type: "period", total: 20, before_correct: 18, after_correct: 18 },
        { type: "benefit", total: 16, before_correct: 12, after_correct: 12 },
      ],
      errors_before: { MISSING_BASE_DATE: 11, MISSING_EXCEPTION: 5, WRONG_TABLE_VALUE: 4, EVIDENCE_MISMATCH: 2 },
      errors_after: { MISSING_BASE_DATE: 3, MISSING_EXCEPTION: 5, WRONG_TABLE_VALUE: 4, EVIDENCE_MISMATCH: 2 },
      regressions: [
        { notice_title: "청년 취업 사관학교 하반기 모집 (가상)", condition_type: "age",
          note: "교정 전에는 맞았는데, 교정 후 '접수 마감일 기준'을 공고일 기준으로 잘못 붙임" },
      ],
    },
  ],
};

/*
 * 수집 현황 (아직 API 없음 → 예시). DB V2 sources·crawl_runs·crawl_failures 칸 이름을 따른다.
 * 제안: GET /sources (마지막 수집 실행 포함), GET /crawl-runs?limit=, GET /crawl-failures?limit=
 */
const MOCK_SOURCES = [
  {
    source_id: 1, organization_name: "서울특별시 (가상)", board_name: "청년 지원 공고 (가상)",
    list_url: "https://example.org/demo-board", is_active: true,
    robots_checked_at: "2026-11-12T09:00:00+09:00", robots_allowed: true,
    last_run: { crawl_run_id: 5, status: "completed", started_at: "2026-12-17T03:00:00+09:00", finished_at: "2026-12-17T03:02:41+09:00",
      found_count: 24, new_count: 2, changed_count: 1, failed_count: 1 },
  },
  {
    source_id: 2, organization_name: "자치구 (가상)", board_name: "청년 정책 소식 (가상)",
    list_url: "https://example.org/district-board", is_active: false,
    robots_checked_at: null, robots_allowed: null, last_run: null,
  },
];
const MOCK_CRAWL_RUNS = [
  { crawl_run_id: 5, source_id: 1, status: "completed", started_at: "2026-12-17T03:00:00+09:00", finished_at: "2026-12-17T03:02:41+09:00", found_count: 24, new_count: 2, changed_count: 1, failed_count: 1 },
  { crawl_run_id: 4, source_id: 1, status: "failed", started_at: "2026-12-16T03:00:00+09:00", finished_at: "2026-12-16T03:00:10+09:00", found_count: null, new_count: 0, changed_count: 0, failed_count: 1 },
  { crawl_run_id: 3, source_id: 1, status: "completed", started_at: "2026-12-15T03:00:00+09:00", finished_at: "2026-12-15T03:02:05+09:00", found_count: 22, new_count: 0, changed_count: 0, failed_count: 0 },
  { crawl_run_id: 2, source_id: 1, status: "completed", started_at: "2026-11-13T03:00:00+09:00", finished_at: "2026-11-13T03:01:52+09:00", found_count: 22, new_count: 0, changed_count: 1, failed_count: 0 },
  { crawl_run_id: 1, source_id: 1, status: "completed", started_at: "2026-11-12T03:00:00+09:00", finished_at: "2026-11-12T03:03:30+09:00", found_count: 22, new_count: 22, changed_count: 0, failed_count: 1 },
];
const MOCK_CRAWL_FAILURES = [
  { id: 3, source_id: 1, crawl_run_id: 5, stage: "download_file", target_title: "모집공고문.hwp", target_url: "https://example.org/demo-board/002/file/1",
    reason: "HTTP 503 — 다음 수집 때 다시 받음", failed_at: "2026-12-17T03:02:30+09:00" },
  { id: 2, source_id: 1, crawl_run_id: 4, stage: "connect", target_title: null, target_url: null,
    reason: "연결 시간 초과 (10초)", failed_at: "2026-12-16T03:00:10+09:00" },
  { id: 1, source_id: 1, crawl_run_id: 1, stage: "extract_text", target_title: "신청서 양식.pdf", target_url: "https://example.org/demo-board/007/file/2",
    reason: "글자 없는 스캔 PDF — 글자 인식(OCR) 필요", failed_at: "2026-11-12T03:03:20+09:00" },
];

/*
 * 공고 버전 목록 (아직 API 없음 → 예시). 제안: GET /notices/{notice_id}/versions  (오래된 순)
 * 샘플 DB의 v1 본문은 자리표시라, 예시에서는 "마감 연장·기준일 추가" 수정을 가정한 v1을 쓴다.
 */
const MOCK_VERSIONS = {
  "https://example.org/demo-board/001": [
    {
      notice_version_id: 1, version_no: 1, title: "2026년 청년 월세 한시 특별지원 2차 모집",
      posted_raw: "2026.11.10", collected_at: "2026-11-12T03:00:00+09:00",
      body_text:
        "2026년 청년 월세 한시 특별지원 2차 모집 공고\n\n" +
        "1. 지원 내용\n월 최대 20만 원, 최장 12개월 지원합니다.\n\n" +
        "2. 신청 대상\n신청 대상은 만 19세 이상 34세 이하입니다.\n\n" +
        "3. 신청 기간\n2026. 11. 17.(월) 10:00 ~ 2026. 11. 24.(월) 18:00",
    },
  ],
};

/* ------------------------------------------------------------------ */
/* API 층                                                               */
/* ------------------------------------------------------------------ */

// 서비스 백엔드 오류 응답 {code, message, details}를 담는 오류
class ApiError extends Error {
  constructor(status, body) {
    super(body?.message || `HTTP ${status}`);
    this.status = status;
    this.code = body?.code || null;
    this.details = body?.details || [];
  }
  // 백엔드에 아직 없는 주소 (공통 오류 형식이 아닌 404·405)
  get notImplemented() { return (this.status === 404 || this.status === 405) && !this.code; }
}

async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers: { Accept: "application/json", ...(options.body ? { "Content-Type": "application/json" } : {}) },
    });
  } catch (e) {
    const err = new Error("API 서버에 연결하지 못했습니다");
    err.network = true;
    throw err;
  }
  const text = await res.text();
  const body = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, body);
  return body;
}

// 아직 없는 API면(공통 오류 형식이 아닌 404·405) 예시 데이터로 대신한다. { data, source: "api" | "mock" }
async function withMockFallback(call, mock) {
  if (API_BASE) {
    try {
      return { data: await call(), source: "api" };
    } catch (e) {
      if (!(e instanceof ApiError && e.notImplemented)) throw e;
    }
  }
  return { data: mock(), source: "mock" };
}

const api = {
  // GET /notices — 있음
  async listNotices() {
    if (!API_BASE) return structuredClone(MOCK_NOTICES);
    return request("/notices?limit=200");
  },

  // GET /notices/{notice_id}/runs/latest — 아직 없음 → 예시 결과
  // 응답 제안: { before: 실행, after: 실행|null }  (실행 = extraction_run_id, status, applied_memory_ids, conditions)
  async getRun(notice) {
    if (API_BASE) {
      try {
        return { ...(await request(`/notices/${notice.notice_id}/runs/latest`)), source: "api" };
      } catch (e) {
        if (!(e instanceof ApiError && e.notImplemented)) throw e;
      }
    }
    const mock = MOCK_RUNS[notice.url];
    return mock ? { ...resolveMockRun(structuredClone(mock), notice), source: "mock" } : null;
  },

  // POST /runs — 아직 없음
  async startReading(body) {
    if (API_BASE) {
      try {
        return { ...(await request("/runs", { method: "POST", body: JSON.stringify(body) })), saved: true };
      } catch (e) {
        if (!(e instanceof ApiError && e.notImplemented)) throw e;
      }
    }
    await sleep(600);
    return { extraction_run_id: null, status: "queued", saved: false };
  },

  // POST /reviews — 아직 없음 (DB condition_reviews 칸 이름으로 보낸다)
  async submitReview(payload) {
    if (API_BASE) {
      try {
        return { ...(await request("/reviews", { method: "POST", body: JSON.stringify(payload) })), saved: true };
      } catch (e) {
        if (!(e instanceof ApiError && e.notImplemented)) throw e;
      }
    }
    await sleep(200);
    return { review_id: null, saved: false };
  },

  // GET /correction-memories?status= — 있음
  async listMemories(status) {
    if (!API_BASE) return structuredClone(MOCK_MEMORIES.filter((m) => !status || m.status === status));
    return request(`/correction-memories${status ? `?status=${encodeURIComponent(status)}` : ""}`);
  },

  // GET /correction-memories/{id} — 있음. 없는 지침이면 null
  async getMemory(id) {
    if (!API_BASE) return structuredClone(MOCK_MEMORIES.find((m) => m.id === id) || null);
    try {
      return await request(`/correction-memories/${id}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  },

  // GET /notices/{notice_id}/versions — 아직 없음 → 예시. 지금 버전(공고 자체)을 마지막에 붙여 돌려준다
  async listVersions(notice) {
    const current = { notice_version_id: notice.notice_version_id, version_no: notice.version_no, title: notice.title,
      posted_raw: notice.posted_raw, collected_at: notice.collected_at,
      body_text: notice.documents.find((d) => d.document_id.startsWith("body-"))?.text ?? "" };
    const res = await withMockFallback(
      () => request(`/notices/${notice.notice_id}/versions`),
      () => [...structuredClone(MOCK_VERSIONS[notice.url] || []), current],
    );
    res.data.sort((a, b) => a.version_no - b.version_no);
    return res;
  },

  // GET /evaluations/latest — 아직 없음 → 예시 수치
  async getEvaluation() {
    return withMockFallback(() => request("/evaluations/latest"), () => structuredClone(MOCK_EVALUATION));
  },

  // GET /sources, /crawl-runs, /crawl-failures — 아직 없음 → 예시
  async listSources() {
    return withMockFallback(() => request("/sources"), () => structuredClone(MOCK_SOURCES));
  },
  async listCrawlRuns() {
    return withMockFallback(() => request("/crawl-runs?limit=20"), () => structuredClone(MOCK_CRAWL_RUNS));
  },
  async listCrawlFailures() {
    return withMockFallback(() => request("/crawl-failures?limit=20"), () => structuredClone(MOCK_CRAWL_FAILURES));
  },
};

// 예시 실행의 근거 문서("body", "att:파일이름")를 이 공고의 실제 document_id로 바꾼다
function resolveMockRun(run, notice) {
  const body = notice.documents.find((d) => d.document_id.startsWith("body-"));
  const resolve = (ref) => {
    if (ref === "body") return body?.document_id;
    if (ref.startsWith("att:")) return notice.documents.find((d) => d.label.endsWith(ref.slice(4)))?.document_id;
    return ref;
  };
  for (const r of [run.before, run.after]) {
    if (!r) continue;
    r.notice_version_id = notice.notice_version_id;
    for (const c of r.conditions) c.evidence.document_id = resolve(c.evidence.document_id) ?? c.evidence.document_id;
  }
  return run;
}

/* ------------------------------------------------------------------ */
/* 상태                                                                 */
/* ------------------------------------------------------------------ */

const state = {
  notices: [],
  runs: new Map(),       // notice_id → { before, after, source, memories }
  current: null,         // 선택한 공고
  selectedConditionId: null,
  docId: null,
  reviews: [],           // 이번 세션에서 남긴 검토 { payload, meta }
  reviewTarget: null,
  query: "",             // 공고 검색어
  memories: [],          // 교정 기억 탭 목록
  memoryFilter: "",
  panelFilter: "all",
  prefetch: null,        // 읽기 결과 미리 불러오기 진행 { done, total }
  apiFailed: false,
  page: "notices",       // notices | queue | eval | crawl
  queueFilter: "needs_review",
  queueIndex: 0,         // 확인 목록에서 키보드로 고른 줄
  tab: "conditions",     // 공고 화면의 탭
};

const STATUS_LABEL = {
  queued: "대기 중", running: "읽는 중", completed: "읽기 완료", needs_review: "확인 필요",
  failed: "실패", stopped: "중지됨", candidate: "AI 제안", verified: "확인됨",
  rejected: "틀림", retired: "사용 중지", none: "읽기 전", loading: "불러오는 중",
};
const MEMORY_STATUS_LABEL = { ...STATUS_LABEL, candidate: "후보", verified: "적용 중" };
const ERROR_LABEL = {
  MISSING_BASE_DATE: "기준일 누락", WRONG_TABLE_VALUE: "표 값 오류",
  MISSING_EXCEPTION: "예외 조건 누락", EVIDENCE_MISMATCH: "근거 불일치",
  MISSING_BODY: "본문 누락", MISSING_ATTACHMENT: "첨부 누락",
  DEADLINE_DATE_MISMATCH: "마감 날짜 오류", DEADLINE_TIME_MISMATCH: "마감 시각 오류", UNKNOWN: "기타",
};
const BASE_DATE_LABEL = { notice_date: "공고일 기준", apply_date: "신청일 기준" };
const CONDITION_NAME = { age: "나이", income: "소득", period: "기간", benefit: "지원 내용", residence: "거주지" };
const SCOPE_LABEL = {
  source_ids: "출처", document_types: "문서", condition_types: "조건", structure_type: "구조",
};

/* ------------------------------------------------------------------ */
/* 조회 도우미                                                          */
/* ------------------------------------------------------------------ */

// undefined = 아직 불러오기 전, null = 읽기 결과 없음
function runOf(notice) {
  if (!notice || !state.runs.has(notice.notice_id)) return undefined;
  const r = state.runs.get(notice.notice_id);
  return r ? r.after || r.before : null;
}

// 화면에 보이는 조건 상태: 이번 세션에서 검토했으면 그 결과
function conditionStatus(c, run) {
  const rv = findReview(c, run);
  return rv ? rv.payload.result_status : c.status;
}

function findReview(c, run) {
  return state.reviews.find((r) => r.payload.extraction_condition_id === c.condition_id && r.meta.extraction_run_id === run.extraction_run_id);
}

// 실행 상태에는 needs_review가 없다(규칙). 읽기가 끝났고 확인 필요한 조건이 있으면 화면에서 "확인 필요"로 보여 준다.
function displayRunStatus(run) {
  if (run === undefined) return "loading";
  if (!run) return "none";
  if (run.status === "completed" && run.conditions.some((c) => conditionStatus(c, run) === "needs_review")) return "needs_review";
  return run.status;
}

/* ------------------------------------------------------------------ */
/* 렌더링                                                               */
/* ------------------------------------------------------------------ */

// 제목, 기관, 원문(본문·첨부)에서 검색어를 찾는다. 공백으로 나눈 단어가 모두 들어 있어야 한다.
function filteredNotices() {
  const words = state.query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return state.notices;
  return state.notices.filter((n) => {
    const hay = [n.title, n.agency, ...n.documents.map((d) => d.text || "")].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

// 상단에는 몇 건만 두고(지금 보는 공고는 항상), 나머지는 '전체 공고' 목록에서 고른다
const NAV_LIMIT = 5;

function renderNoticeList() {
  const ul = $("#notice-list");
  ul.innerHTML = "";
  $("#notice-more").innerHTML = "";
  if (!state.notices.length) {
    ul.append(el("li", { class: "empty-result" }, "공고 없음"));
    return;
  }
  const list = filteredNotices();
  if (!list.length) {
    ul.append(el("li", { class: "empty-result" }, `‘${state.query.trim()}’ 검색 결과 없음`));
    return;
  }
  let shown = list.slice(0, NAV_LIMIT);
  if (state.current && list.includes(state.current) && !shown.includes(state.current)) shown = [state.current, ...shown.slice(0, NAV_LIMIT - 1)];
  for (const n of shown) {
    const status = displayRunStatus(runOf(n));
    const b = el("button", { type: "button", class: `s-${status}`, title: `${STATUS_LABEL[status]} · ${fmtPosted(n)} 게시` }, [
      el("span", { class: "dot" }),
      n.title,
    ]);
    if (n.notice_id === state.current?.notice_id) b.setAttribute("aria-current", "true");
    b.onclick = () => selectNotice(n.notice_id);
    ul.append(el("li", {}, b));
  }
  // '전체 공고' 버튼은 가로로 넘기는 목록 밖, 오른쪽에 고정
  const moreBox = $("#notice-more");
  moreBox.innerHTML = "";
  if (list.length > shown.length || state.notices.length > NAV_LIMIT) {
    const more = el("button", { type: "button", class: "more-btn", "aria-haspopup": "dialog" },
      state.query.trim() ? `검색 결과 ${list.length}건` : `전체 공고 ${list.length}건`);
    more.onclick = openNoticePanel;
    moreBox.append(more);
  }
  if ($("#notice-panel").open) renderNoticePanel();
}

/* ------------------------------------------------------------------ */
/* 전체 공고 목록 (공고가 많을 때)                                         */
/* ------------------------------------------------------------------ */

const PANEL_FILTERS = {
  all: { label: "전체", test: () => true },
  needs_review: { label: "확인 필요", test: (st) => st === "needs_review" },
  none: { label: "읽기 전", test: (st) => st === "none" || st === "queued" },
  completed: { label: "읽기 완료", test: (st) => st === "completed" },
};

function openNoticePanel() {
  renderNoticePanel();
  $("#notice-panel").showModal();
  $("#panel-search").value = state.query;
  $("#panel-search").focus();
}

function renderNoticePanel() {
  const box = $("#panel-list");
  box.innerHTML = "";
  document.querySelectorAll(".panel-filter").forEach((b) => {
    const f = b.dataset.filter;
    const n = filteredNotices().filter((x) => PANEL_FILTERS[f].test(displayRunStatus(runOf(x)))).length;
    b.classList.toggle("active", f === state.panelFilter);
    b.textContent = `${PANEL_FILTERS[f].label} ${n}`;
  });
  const list = filteredNotices().filter((n) => PANEL_FILTERS[state.panelFilter].test(displayRunStatus(runOf(n))));
  if (!list.length) { box.append(el("li", { class: "panel-empty" }, "해당하는 공고가 없습니다.")); return; }
  for (const n of list) {
    const st = displayRunStatus(runOf(n));
    const b = el("button", { type: "button", class: `panel-row s-${st}` }, [
      el("span", { class: "dot" }),
      el("span", { class: "panel-title" }, n.title),
      el("span", { class: "panel-meta" }, `${n.agency} · ${fmtPosted(n)} 게시`),
      el("span", { class: "panel-state" }, STATUS_LABEL[st]),
    ]);
    if (n.notice_id === state.current?.notice_id) b.setAttribute("aria-current", "true");
    b.onclick = () => {
      $("#notice-panel").close();
      if (state.page !== "notices") location.hash = "#/notices";
      selectNotice(n.notice_id);
    };
    box.append(el("li", {}, b));
  }
}

async function selectNotice(noticeId) {
  state.current = state.notices.find((n) => n.notice_id === noticeId);
  state.selectedConditionId = null;
  state.docId = state.current.documents[0]?.document_id ?? null;
  await loadRun(state.current);
  renderNoticeList();
  renderNotice();
  syncHash();
}

async function loadRun(notice) {
  try {
    const run = await api.getRun(notice);
    if (run) run.memories = await loadAppliedMemories(run);
    state.runs.set(notice.notice_id, run);
  } catch (e) {
    showError(e);
    state.runs.set(notice.notice_id, null);
  }
}

// 교정 후 실행에 적용된 교정 지침을 GET /correction-memories/{id}로 불러온다
async function loadAppliedMemories(run) {
  const ids = run.after?.applied_memory_ids || [];
  const found = await Promise.all(ids.map((id) => api.getMemory(id).catch(() => null)));
  return ids.map((id, i) => found[i] || { id, missing: true });
}

function isDemo(n) {
  return n.is_demo ?? (n.url || "").startsWith("https://example.org/");
}

function renderNotice() {
  const n = state.current;
  $("#empty-state").hidden = true;
  $("#notice-view").hidden = false;

  const meta = $("#notice-meta");
  meta.innerHTML = "";
  meta.append(`${n.agency}${n.board_name ? ` · ${n.board_name}` : ""}, ${fmtPosted(n)} 게시`);
  if (n.version_no > 1) {
    const chip = el("button", { type: "button", class: "chip link", title: "수정 이력 보기" }, `수정본 v${n.version_no}`);
    chip.onclick = () => $('.view-tab[data-tab="history"]').click();
    meta.append(chip);
  }
  if (isDemo(n)) meta.append(el("span", { class: "demo" }, "가상 공고"));
  if (n.url && !isDemo(n)) {
    const a = el("a", { href: n.url, target: "_blank", rel: "noopener" }, "원문 보기");
    meta.append(a);
  }
  $("#notice-title").textContent = n.title;

  const run = runOf(n);
  const st = $("#run-status");
  st.innerHTML = "";
  const status = displayRunStatus(run);
  st.append(el("b", { class: `s-${status}` }, STATUS_LABEL[status]), ` ${fmtTime(n.collected_at)} 수집본`);
  const src = state.runs.get(n.notice_id)?.source;
  if (API_BASE && src === "mock") st.append(el("span", { class: "chip", title: "읽기 결과 API가 아직 없어 예시 결과를 붙였습니다" }, "예시 읽기 결과"));

  renderDocTabs();
  renderConditions();
  renderSource();
  renderCompare();
  renderReviews();
  renderHistory();
}

function docLabel(d) {
  return d.label.replace(/^첨부 · /, "");
}

function renderDocTabs() {
  const box = $("#doc-tabs");
  box.innerHTML = "";
  box.setAttribute("role", "tablist");
  for (const d of state.current.documents) {
    const waiting = d.text == null;
    const t = el("button", { type: "button", class: `doc-tab${waiting ? " waiting" : ""}`, role: "tab", "aria-selected": String(d.document_id === state.docId) },
      [docLabel(d), el("small", {}, waiting ? downloadLabel(d) : d.document_type.toUpperCase())]);
    t.onclick = () => { state.docId = d.document_id; state.selectedConditionId = null; renderDocTabs(); renderConditions(); renderSource(); };
    box.append(t);
  }
}

function downloadLabel(d) {
  return { pending: "다운로드 대기", failed: "다운로드 실패", downloaded: "글자 추출 전" }[d.download_status] || "글자 없음";
}

function renderConditions() {
  const box = $("#condition-list");
  box.innerHTML = "";
  const run = runOf(state.current);
  if (!run) {
    $("#applied-memory").textContent = "AI가 읽은 조건";
    box.append(el("li", { class: "note empty-note" }, "아직 읽은 결과가 없습니다. ‘다시 읽기’로 읽기를 요청하세요."));
    return;
  }

  $("#applied-memory").textContent = run.applied_memory_ids.length
    ? `조건 ${run.conditions.length}개 · 교정 기억 ${run.applied_memory_ids.length}개 적용`
    : `조건 ${run.conditions.length}개 · 교정 기억 없음`;

  run.conditions.forEach((c, i) => {
    const doc = state.current.documents.find((d) => d.document_id === c.evidence.document_id);
    const quoteFound = !!(doc?.text && c.evidence.quote && doc.text.includes(c.evidence.quote));
    const reviewed = findReview(c, run);
    const status = conditionStatus(c, run);
    const where = c.evidence.document_id === state.docId ? "" : ` (${doc ? docLabel(doc) : "문서 없음"}${c.evidence.page ? ` ${c.evidence.page}쪽` : ""})`;
    const active = String(state.selectedConditionId) === String(c.condition_id);

    const li = el("li", { class: `note s-${status} ${active ? "active" : ""}`, tabindex: "0" }, [
      el("div", { class: "note-top" }, [
        el("span", { class: "note-num" }, String(i + 1)),
        el("span", { class: "note-label" }, c.label || CONDITION_NAME[c.type] || c.type),
        el("span", { class: "note-state" }, STATUS_LABEL[status]),
      ]),
      el("p", { class: "note-value" }, fmtValue(c)),
      baseDateLine(c),
      where ? el("p", { class: "note-sub" }, `근거${where}`) : null,
      quoteFound ? null : el("p", { class: "note-warn" }, "근거 문장이 원문에 없음"),
      c.review_reason ? el("p", { class: "note-why" }, `검토 필요: ${c.review_reason}`) : null,
      reviewed ? el("p", { class: "note-mine" }, reviewed.payload.verdict === "correct"
        ? "검토: 맞음"
        : `검토: ${ERROR_LABEL[reviewed.payload.error_type] || reviewed.payload.error_type} — ${reviewed.payload.reason}`) : null,
      el("div", { class: "note-actions" }, [
        linkBtn("맞음", "", (e) => { e.stopPropagation(); quickVerify(c, run); }),
        linkBtn("틀림", "red", (e) => { e.stopPropagation(); openReview(c, run, i + 1); }),
      ]),
    ]);
    li.onclick = () => selectCondition(c);
    li.onkeydown = (e) => { if (e.key === "Enter") selectCondition(c); };
    box.append(li);
  });
}

function baseDateLine(c) {
  if (c.type !== "age") return null;
  if (!c.base_date) return el("p", { class: "note-sub missing" }, "기준일 없음");
  return el("p", { class: "note-sub" }, BASE_DATE_LABEL[c.base_date] || c.base_date);
}

function selectCondition(c) {
  state.selectedConditionId = c.condition_id;
  if (state.current.documents.some((d) => d.document_id === c.evidence.document_id)) state.docId = c.evidence.document_id;
  renderDocTabs();
  renderConditions();
  renderSource();
  const m = $(`.sheet mark[data-cid="${c.condition_id}"]`);
  if (m) m.scrollIntoView({ block: "center", behavior: "smooth" });
}

function renderSource() {
  const box = $("#source-text");
  box.innerHTML = "";
  const doc = state.current.documents.find((d) => d.document_id === state.docId);
  if (!doc) { box.append(el("p", { class: "sheet-empty" }, "원문 문서가 없습니다.")); return; }
  if (doc.text == null) {
    box.append(el("p", { class: "sheet-empty" }, {
      pending: "첨부 다운로드 대기 중입니다. 수집 프로그램이 파일을 받고 글자를 추출하면 여기에 표시됩니다.",
      failed: "첨부 다운로드에 실패했습니다. 수집 기록을 확인하세요.",
      downloaded: "첨부는 받았지만 아직 글자를 추출하지 않았습니다.",
    }[doc.download_status] || "표시할 글자가 없습니다."));
    return;
  }

  // 이 문서에 근거가 있는 조건마다 형광펜과 각주 번호를 단다
  const run = runOf(state.current);
  let html = escapeHtml(doc.text);
  (run?.conditions || []).forEach((c, i) => {
    if (c.evidence.document_id !== doc.document_id || !c.evidence.quote) return;
    const eq = escapeHtml(c.evidence.quote);
    if (!html.includes(eq)) return;
    const status = conditionStatus(c, run);
    const cls = [status === "needs_review" ? "review" : "", String(state.selectedConditionId) === String(c.condition_id) ? "active" : ""].join(" ");
    html = html.replace(eq, `<mark data-cid="${c.condition_id}" class="${cls}">${eq}<sup>${i + 1}</sup></mark>`);
  });
  box.innerHTML = html;
  box.querySelectorAll("mark").forEach((m) => {
    m.onclick = () => selectCondition(run.conditions.find((c) => String(c.condition_id) === m.dataset.cid));
  });
}

function memoryCard(m) {
  if (m.missing) return el("div", { class: "card memory-slip" }, [el("span", { class: "tag" }, "교정 기억"), el("p", { class: "scope" }, `지침 #${m.id}을 찾을 수 없음`)]);
  return el("div", { class: `card memory-slip s-${m.status}` }, [
    el("span", { class: "tag" }, `${MEMORY_STATUS_LABEL[m.status] || m.status}`),
    el("blockquote", {}, m.instruction),
    el("p", { class: "scope" }, [
      `${m.memory_key} v${m.version} · ${ERROR_LABEL[m.error_type] || m.error_type}`,
      m.applies_when ? ` · ${m.applies_when}` : "",
    ].join("")),
    el("p", { class: "scope" }, `적용 범위 ${fmtScope(m.scope)} · ${fmtValidation(m.validation)}`),
  ]);
}

function renderCompare() {
  const box = $("#compare-body");
  box.innerHTML = "";
  const r = state.runs.get(state.current.notice_id);
  if (!r?.after) {
    box.append(el("div", { class: "card compare-empty" },
      "교정 후 결과 없음. 조건에서 ‘틀림’으로 수정 내용을 남기면 검증 후 다시 읽은 결과가 표시됩니다."));
    return;
  }

  for (const m of r.memories || []) box.append(memoryCard(m));

  const ul = el("ol", { class: "card corrections" });
  let fixed = 0;
  for (const b of r.before.conditions) {
    const a = r.after.conditions.find((x) => x.type === b.type && (x.label || "") === (b.label || ""));
    const changed = a && JSON.stringify([a.value, a.base_date]) !== JSON.stringify([b.value, b.base_date]);
    if (a && b.status !== "verified" && a.status === "verified") fixed++;
    const shown = a || b;
    ul.append(el("li", { class: `corr s-${shown.status}` }, [
      el("div", { class: "corr-label" }, [b.label || CONDITION_NAME[b.type] || b.type, el("small", {}, STATUS_LABEL[shown.status])]),
      el("div", { class: "corr-body" }, changed
        ? [el("span", { class: "corr-before" }, describe(b)), el("span", { class: "corr-after" }, describe(a)), el("span", { class: "corr-quote" }, `“${a.evidence.quote}”`)]
        : [el("span", { class: "corr-same" }, describe(shown))]),
    ]));
  }
  box.append(ul);
  box.append(el("p", { class: "compare-foot" },
    `실행 #${r.before.extraction_run_id} → #${r.after.extraction_run_id} · 확인됨으로 바뀐 조건 ${fixed}개 · 교정에 쓴 공고 재실행 결과 (새 공고 성능과 별도 집계)`));
}

function describe(c) {
  const v = fmtValue(c);
  if (c.type !== "age") return v;
  return c.base_date ? `${BASE_DATE_LABEL[c.base_date] || c.base_date} ${v}` : `${v} (기준일 없음)`;
}

function renderReviews() {
  renderReviewTools();
  const box = $("#review-list");
  box.innerHTML = "";
  const mine = state.reviews.filter((r) => r.meta.notice_id === state.current.notice_id);
  $("#review-count").textContent = mine.length;
  if (!mine.length) {
    box.append(el("div", { class: "card compare-empty" }, "검토 기록 없음"));
    return;
  }
  for (const r of [...mine].reverse()) {
    const p = r.payload;
    box.append(el("div", { class: `card review-item s-${p.result_status}` }, [
      el("h4", {}, `${r.meta.label}: ${p.verdict === "correct" ? "맞음" : ERROR_LABEL[p.error_type] || p.error_type}`),
      el("p", {}, `${p.reason || "원문과 일치"} (${fmtTime(r.meta.reviewed_at)}, ${STATUS_LABEL[p.result_status]})`),
      el("p", { class: r.meta.saved ? "saved" : "unsaved" }, r.meta.saved
        ? `서버 저장됨 · review_id ${r.meta.review_id}`
        : "서버 저장 안 됨 (검토 저장 API 준비 전, 이 화면에만 기록)"),
      el("details", {}, [el("summary", {}, "POST /reviews 전송 데이터"), el("pre", {}, JSON.stringify(p, null, 2))]),
    ]));
  }
}

async function loadMemories() {
  const box = $("#memory-list");
  box.innerHTML = "";
  box.append(el("div", { class: "card compare-empty" }, "불러오는 중…"));
  try {
    state.memories = await api.listMemories(state.memoryFilter);
  } catch (e) {
    state.memories = [];
    showError(e);
  }
  renderMemories();
}

function renderMemories() {
  const box = $("#memory-list");
  box.innerHTML = "";
  $("#memory-count").textContent = state.memories.length;
  if (!state.memories.length) {
    box.append(el("div", { class: "card compare-empty" }, state.memoryFilter
      ? `‘${MEMORY_STATUS_LABEL[state.memoryFilter]}’ 상태의 교정 지침 없음`
      : "저장된 교정 지침 없음"));
    return;
  }
  for (const m of state.memories) box.append(memoryCard(m));
}

/* ------------------------------------------------------------------ */
/* 동작                                                                 */
/* ------------------------------------------------------------------ */

async function startReading() {
  const n = state.current;
  const button = $("#run-btn");
  button.disabled = true;
  button.textContent = "요청 중…";
  try {
    const res = await api.startReading({ task_id: "notice_reading", notice_version_id: n.notice_version_id });
    await loadRun(n);
    toast(res.saved ? `읽기 요청됨 · 실행 #${res.extraction_run_id}` : "읽기 요청 API 준비 전 · 예시 결과 표시");
  } catch (e) {
    showError(e);
  } finally {
    button.disabled = false;
    button.textContent = "다시 읽기";
    renderNoticeList();
    renderNotice();
  }
}

// opts.quote·opts.documentId: 원문에서 드래그해 고른 올바른 근거
function openReview(c, run, num, notice = state.current, opts = {}) {
  state.reviewTarget = { c, run, notice, evidenceDocId: opts.documentId ?? c.evidence.document_id };
  const form = $("#review-form");
  form.reset();
  form.correct_quote.value = opts.quote ?? (c.evidence.quote || "");
  if (c.type === "age" && !c.base_date) form.error_type.value = "MISSING_BASE_DATE";
  // 신청 기간은 교정 코드가 읽을 수 있게 날짜·시각을 골라서 받는다. 처음엔 AI가 읽은 마감일을 채워 둔다
  const isPeriod = c.type === "period";
  $("#cv-text").hidden = isPeriod;
  form.correct_value.disabled = isPeriod;
  $("#cv-deadline").hidden = !isPeriod;
  form.deadline_date.disabled = form.deadline_time.disabled = !isPeriod;
  form.error_type.dataset.touched = "";
  if (isPeriod) {
    const ai = splitDeadline(c.value?.end);
    form.deadline_date.value = ai.date;
    form.deadline_time.value = ai.time;
  }
  $("#review-target").textContent = `${notice === state.current ? `${num}. ` : `${notice.title} · `}${c.label || c.type} — AI 결과: ${fmtValue(c)}`;
  $("#review-dialog").showModal();
}

// 근거 문서 id("att-{첨부 id}")에서 첨부 번호를 꺼낸다. 본문이면 null (DB: correct_evidence_attachment_id)
function attachmentIdOf(documentId) {
  const m = /^att-(\d+)$/.exec(documentId || "");
  return m ? Number(m[1]) : null;
}

async function saveReview(notice, c, run, payload) {
  const meta = {
    notice_id: notice.notice_id,
    notice_version_id: notice.notice_version_id,
    extraction_run_id: run.extraction_run_id,
    notice_title: notice.title,
    label: c.label || c.type,
    condition_type: c.type,
    ai_value: fmtValue(c),
    ai_evidence_quote: c.evidence.quote || null,
    reviewed_at: new Date().toISOString(),
  };
  try {
    const res = await api.submitReview(payload);
    meta.saved = res.saved;
    meta.review_id = res.review_id ?? null;
  } catch (e) {
    showError(e);
    return false;
  }
  state.reviews = state.reviews.filter((r) => !(r.payload.extraction_condition_id === c.condition_id && r.meta.extraction_run_id === run.extraction_run_id));
  state.reviews.push({ payload, meta });
  persistReviews();
  updateQueueCount();
  renderNoticeList();
  if (state.current) renderNotice();
  if (state.page === "queue") renderQueue();
  return meta.saved;
}

async function submitReview(formData) {
  const { c, run, notice, evidenceDocId } = state.reviewTarget;
  const unsure = formData.get("unsure") === "on";
  const attId = attachmentIdOf(evidenceDocId);
  // 쪽 번호는 AI 근거와 같은 문서일 때만 그대로 쓴다 (다른 문서를 골랐으면 모름)
  const sameDoc = evidenceDocId === c.evidence.document_id;
  const payload = {
    extraction_condition_id: c.condition_id,
    verdict: "wrong",
    result_status: unsure ? "needs_review" : "rejected",
    error_type: formData.get("error_type"),
    correct_value: c.type === "period" ? deadlineValue(formData) : formData.get("correct_value") || null,
    correct_evidence_attachment_id: attId,
    correct_evidence_page: attId && sameDoc ? c.evidence.page ?? null : null,
    correct_evidence_quote: formData.get("correct_quote") || null,
    reason: formData.get("reason"),
  };
  const saved = await saveReview(notice, c, run, payload);
  toast(saved ? "검토 저장됨" : "검토 기록됨 (서버 저장 API 준비 전)");
}

async function quickVerify(c, run, notice = state.current) {
  const payload = {
    extraction_condition_id: c.condition_id,
    verdict: "correct",
    result_status: "verified",
    error_type: null,
    correct_value: null,
    correct_evidence_attachment_id: null,
    correct_evidence_page: null,
    correct_evidence_quote: null,
    reason: null,
  };
  const saved = await saveReview(notice, c, run, payload);
  toast(saved ? "맞음 저장됨" : "맞음 기록됨 (서버 저장 API 준비 전)");
}

// 마감일 값("2026-03-13 16:00" 또는 "2026-03-13")을 날짜·시각 칸으로 나눈다
function splitDeadline(v) {
  const m = /^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?/.exec(typeof v === "string" ? v : "");
  return { date: m ? m[1] : "", time: m && m[2] ? m[2] : "" };
}
// 교정 코드 형식: {"end": "YYYY-MM-DD HH:MM"}, 시각이 없으면 {"end": "YYYY-MM-DD"}. 날짜를 비우면 값 없음
function deadlineValue(formData) {
  const date = formData.get("deadline_date");
  if (!date) return null;
  const time = formData.get("deadline_time");
  return { end: time ? `${date} ${time}` : date };
}
// 고른 마감일이 AI 값과 날짜가 다르면 '마감 날짜 오류', 시각만 다르면 '마감 시각 오류'를 미리 골라 둔다 (직접 바꿨으면 건드리지 않음)
function setupDeadlineFields() {
  const form = $("#review-form");
  form.error_type.addEventListener("change", () => { form.error_type.dataset.touched = "1"; });
  const check = () => {
    const date = form.deadline_date.value;
    const time = form.deadline_time.value;
    form.deadline_date.setCustomValidity(time && !date ? "시각을 넣으려면 날짜도 골라 주세요" : "");
    const c = state.reviewTarget?.c;
    if (!c || c.type !== "period" || form.error_type.dataset.touched || !date) return;
    const ai = splitDeadline(c.value?.end);
    if (date !== ai.date) form.error_type.value = "DEADLINE_DATE_MISMATCH";
    else if (time !== ai.time) form.error_type.value = "DEADLINE_TIME_MISMATCH";
  };
  form.deadline_date.addEventListener("input", check);
  form.deadline_time.addEventListener("input", check);
}

/* ------------------------------------------------------------------ */
/* 원문에서 글자를 드래그해 올바른 근거로 지정                              */
/* ------------------------------------------------------------------ */

function selectedSheetText() {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
  const range = sel.getRangeAt(0);
  const sheet = $("#source-text");
  if (!sheet.contains(range.commonAncestorContainer)) return null;
  const frag = range.cloneContents();
  frag.querySelectorAll("sup").forEach((x) => x.remove()); // 각주 번호는 빼고
  const text = frag.textContent.replace(/\s+\n/g, "\n").trim();
  return text.length >= 2 ? { text, rect: range.getBoundingClientRect() } : null;
}

function hidePickMenu() {
  $("#pick-menu").hidden = true;
}

function showPickMenu() {
  const picked = selectedSheetText();
  const run = runOf(state.current);
  if (!picked || !run?.conditions.length) { hidePickMenu(); return; }
  const menu = $("#pick-menu");
  menu.innerHTML = "";
  menu.append(el("p", { class: "pick-title" }, "이 문장을 올바른 근거로 — 어떤 조건?"));
  // 지금 고른 조건을 맨 앞에
  const order = [...run.conditions.keys()].sort((a, b) =>
    (String(run.conditions[b].condition_id) === String(state.selectedConditionId)) - (String(run.conditions[a].condition_id) === String(state.selectedConditionId)));
  for (const i of order) {
    const c = run.conditions[i];
    const btn = el("button", { type: "button", class: String(c.condition_id) === String(state.selectedConditionId) ? "primary" : "" },
      `${i + 1}. ${c.label || CONDITION_NAME[c.type] || c.type}`);
    btn.onmousedown = (e) => e.preventDefault(); // 누르는 순간 선택이 풀리지 않게
    btn.onclick = () => {
      hidePickMenu();
      openReview(c, run, i + 1, state.current, { quote: picked.text, documentId: state.docId });
    };
    menu.append(btn);
  }
  menu.hidden = false;
  const r = picked.rect;
  const left = Math.min(window.innerWidth - menu.offsetWidth - 12, Math.max(12, r.left + r.width / 2 - menu.offsetWidth / 2));
  const top = r.bottom + 8 + menu.offsetHeight > window.innerHeight ? r.top - menu.offsetHeight - 8 : r.bottom + 8;
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
}

function setupQuotePicker() {
  const sheet = $("#source-text");
  sheet.addEventListener("mouseup", () => setTimeout(showPickMenu, 0));
  sheet.addEventListener("keyup", (e) => { if (e.shiftKey) showPickMenu(); });
  document.addEventListener("mousedown", (e) => { if (!e.target.closest("#pick-menu")) hidePickMenu(); });
  window.addEventListener("scroll", hidePickMenu, { passive: true });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hidePickMenu(); });
}

/* ------------------------------------------------------------------ */
/* 수정 이력: 버전 사이 본문 비교                                          */
/* ------------------------------------------------------------------ */

// 두 배열의 최장 공통 부분열로 같음/지움/추가 순서를 만든다 (공고 본문 크기라 O(n·m)로 충분)
function diffSeq(a, b) {
  const n = a.length, m = b.length;
  const dp = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
    dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  }
  const out = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { out.push({ op: "same", a: a[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push({ op: "del", a: a[i++] }); }
    else { out.push({ op: "add", b: b[j++] }); }
  }
  while (i < n) out.push({ op: "del", a: a[i++] });
  while (j < m) out.push({ op: "add", b: b[j++] });
  return out;
}

// 줄 단위 비교 후, 지운 줄 바로 뒤에 추가된 줄은 "바뀐 줄"로 묶어 단어 단위로 다시 비교한다
function diffLines(oldText, newText) {
  const ops = diffSeq(oldText.split("\n"), newText.split("\n"));
  const rows = [];
  for (let k = 0; k < ops.length; k++) {
    const o = ops[k];
    if (o.op === "same") { rows.push({ kind: "same", text: o.a }); continue; }
    // 연속된 지움·추가 덩어리를 모은다
    const dels = [], adds = [];
    while (k < ops.length && ops[k].op !== "same") {
      if (ops[k].op === "del") dels.push(ops[k].a); else adds.push(ops[k].b);
      k++;
    }
    k--;
    const pairs = Math.min(dels.length, adds.length);
    for (let p = 0; p < pairs; p++) rows.push({ kind: "change", old: dels[p], new: adds[p] });
    for (const d of dels.slice(pairs)) rows.push({ kind: "del", text: d });
    for (const a of adds.slice(pairs)) rows.push({ kind: "add", text: a });
  }
  return rows;
}

function wordDiff(oldLine, newLine) {
  const tok = (t) => t.split(/(\s+)/).filter((x) => x !== "");
  return diffSeq(tok(oldLine), tok(newLine));
}

async function renderHistory() {
  const box = $("#history-body");
  box.innerHTML = "";
  const n = state.current;
  box.append(el("div", { class: "card compare-empty" }, "불러오는 중…"));
  let res;
  try {
    res = await api.listVersions(n);
  } catch (e) {
    box.innerHTML = "";
    box.append(el("div", { class: "card compare-empty" }, "수정 이력을 불러오지 못했습니다."));
    showError(e);
    return;
  }
  if (state.current !== n) return; // 그사이 다른 공고를 골랐으면 그만
  box.innerHTML = "";
  const versions = res.data;
  $("#history-count").textContent = Math.max(versions.length - 1, 0);
  if (versions.length < 2) {
    box.append(el("div", { class: "card compare-empty" }, "수정된 적 없는 공고입니다. (버전 1개)"));
    return;
  }
  const head = el("div", { class: "history-head" }, [
    el("p", { class: "muted" }, `버전 ${versions.length}개 · 바로 앞 버전과 비교`),
    res.source === "mock" ? el("span", { class: "chip warn" }, "예시 이전 버전 — 버전 API 준비 전") : null,
  ]);
  box.append(head);

  // 최신 수정부터
  for (let v = versions.length - 1; v >= 1; v--) {
    const prev = versions[v - 1], cur = versions[v];
    const rows = diffLines(prev.body_text || "", cur.body_text || "");
    // 빈 줄만 생기거나 없어진 건 세지 않는다
    const changed = rows.filter((r) => r.kind !== "same" && (r.kind === "change" || (r.text || "").trim())).length;
    const card = el("section", { class: "card history" }, [
      el("div", { class: "history-title" }, [
        el("strong", {}, `v${prev.version_no} → v${cur.version_no}`),
        el("span", { class: "muted" }, `${fmtTime(prev.collected_at)} 수집 → ${fmtTime(cur.collected_at)} 수집`),
        el("span", { class: "chip" }, changed ? `바뀐 줄 ${changed}개` : "본문 같음"),
      ]),
      prev.title !== cur.title ? el("p", { class: "history-retitle" }, [
        "제목: ", el("del", {}, prev.title), " → ", el("ins", {}, cur.title)]) : null,
    ]);
    const pre = el("div", { class: "diff" });
    // 바뀐 곳 앞뒤 2줄만 보이고 나머지 같은 줄은 접는다
    const near = rows.map((r, i) => rows.slice(Math.max(0, i - 2), i + 3).some((x) => x.kind !== "same"));
    let hidden = 0;
    const flush = () => { if (hidden) { pre.append(el("div", { class: "diff-fold" }, `같은 줄 ${hidden}개`)); hidden = 0; } };
    rows.forEach((r, i) => {
      if (r.kind === "same" && !near[i]) { hidden++; return; }
      flush();
      if (r.kind === "same") pre.append(el("div", { class: "diff-line same" }, r.text || " "));
      else if (r.kind === "del") pre.append(el("div", { class: "diff-line del" }, r.text || " "));
      else if (r.kind === "add") pre.append(el("div", { class: "diff-line add" }, r.text || " "));
      else {
        const ops = wordDiff(r.old, r.new);
        pre.append(el("div", { class: "diff-line del" }, ops.filter((o) => o.op !== "add").map((o) => o.op === "del" ? el("mark", {}, o.a) : o.a)));
        pre.append(el("div", { class: "diff-line add" }, ops.filter((o) => o.op !== "del").map((o) => o.op === "add" ? el("mark", {}, o.b) : o.a)));
      }
    });
    flush();
    card.append(pre);
    box.append(card);
  }
  box.append(el("p", { class: "compare-foot" }, "공고가 수정되면 조건을 다시 읽어야 할 수 있습니다. 바뀐 줄에 자격·기간·금액이 있으면 ‘다시 읽기’로 확인하세요."));
}

/* ------------------------------------------------------------------ */
/* 검토 기록 보관·내보내기                                                */
/* 검토 저장 API가 생기기 전에도 남긴 검토를 잃지 않도록 브라우저에 보관하고,   */
/* 역할 5(검증)가 정답·평가 자료로 쓸 수 있게 JSON·CSV로 내보낸다.            */
/* ------------------------------------------------------------------ */

const REVIEW_STORE_KEY = `morph-reviews:${API_BASE || "example"}`;

function loadStoredReviews() {
  try {
    const raw = localStorage.getItem(REVIEW_STORE_KEY);
    const list = raw ? JSON.parse(raw) : [];
    state.reviews = Array.isArray(list) ? list.filter((r) => r && r.payload && r.meta) : [];
  } catch (e) {
    state.reviews = [];
  }
}

function persistReviews() {
  try {
    localStorage.setItem(REVIEW_STORE_KEY, JSON.stringify(state.reviews));
  } catch (e) {
    toast("브라우저에 검토 기록을 보관하지 못했습니다");
  }
}

function renderReviewTools() {
  const box = $("#review-tools");
  box.innerHTML = "";
  const total = state.reviews.length;
  const unsaved = state.reviews.filter((r) => !r.meta.saved).length;
  box.append(el("p", { class: "muted" }, total
    ? `전체 공고 검토 ${total}건${unsaved ? ` · 서버에 저장 안 된 ${unsaved}건은 이 브라우저에 보관 중` : ""}`
    : "아직 남긴 검토가 없습니다."));
  if (!total) return;
  const actions = el("div", { class: "tool-actions" });
  if (API_BASE && unsaved) actions.append(linkBtn(`서버로 다시 보내기 (${unsaved})`, "", resendUnsavedReviews));
  actions.append(
    linkBtn("JSON 내보내기", "", () => exportReviews("json")),
    linkBtn("CSV 내보내기", "", () => exportReviews("csv")),
  );
  const clear = linkBtn("기록 지우기", "red", () => {
    if (clear.dataset.armed !== "1") {
      clear.dataset.armed = "1";
      clear.textContent = "한 번 더 누르면 모두 지워짐";
      setTimeout(() => { if (clear.isConnected) { clear.dataset.armed = ""; clear.textContent = "기록 지우기"; } }, 3000);
      return;
    }
    state.reviews = [];
    persistReviews();
    updateQueueCount();
    renderNoticeList();
    if (state.current) renderNotice();
    toast("검토 기록을 지웠습니다");
  });
  actions.append(clear);
  box.append(actions);
}

// 내보내는 한 줄: 사람이 읽을 정보 + POST /reviews 칸
function reviewExportRows() {
  return state.reviews.map(({ payload: p, meta: m }) => ({
    notice_id: m.notice_id,
    notice_version_id: m.notice_version_id,
    notice_title: m.notice_title || "",
    extraction_run_id: m.extraction_run_id,
    extraction_condition_id: p.extraction_condition_id,
    condition_type: m.condition_type || "",
    condition_label: m.label,
    ai_value: m.ai_value || "",
    ai_evidence_quote: m.ai_evidence_quote || "",
    verdict: p.verdict,
    result_status: p.result_status,
    error_type: p.error_type || "",
    correct_value: p.correct_value == null ? "" : typeof p.correct_value === "string" ? p.correct_value : JSON.stringify(p.correct_value),
    correct_evidence_attachment_id: p.correct_evidence_attachment_id ?? "",
    correct_evidence_page: p.correct_evidence_page ?? "",
    correct_evidence_quote: p.correct_evidence_quote || "",
    reason: p.reason || "",
    reviewed_at: m.reviewed_at,
    saved_to_server: m.saved ? "yes" : "no",
  }));
}

function exportReviews(format) {
  const rows = reviewExportRows();
  const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
  let blob, name;
  if (format === "json") {
    blob = new Blob([JSON.stringify(state.reviews, null, 2)], { type: "application/json" });
    name = `morph-reviews-${stamp}.json`;
  } else {
    const cols = Object.keys(rows[0]);
    const esc = (v) => {
      const t = String(v ?? "");
      return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
    };
    const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\r\n");
    blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8" }); // 엑셀에서 한글이 깨지지 않게 BOM
    name = `morph-reviews-${stamp}.csv`;
  }
  const a = el("a", { href: URL.createObjectURL(blob), download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  toast(`${rows.length}건 내보냄`);
}

async function resendUnsavedReviews() {
  let ok = 0, pending = 0;
  for (const r of state.reviews.filter((x) => !x.meta.saved)) {
    try {
      const res = await api.submitReview(r.payload);
      if (res.saved) { r.meta.saved = true; r.meta.review_id = res.review_id ?? null; ok++; }
      else pending++;
    } catch (e) {
      showError(e);
      break;
    }
  }
  persistReviews();
  renderReviews();
  toast(ok ? `${ok}건 서버에 저장됨` : pending ? "검토 저장 API가 아직 없습니다" : "보낼 기록 없음");
}

/* ------------------------------------------------------------------ */
/* 페이지 이동 (#/notices, #/queue, #/eval, #/crawl)                     */
/* ------------------------------------------------------------------ */

const PAGES = ["notices", "queue", "eval", "crawl"];

function currentPageFromHash() {
  const p = location.hash.replace(/^#\/?/, "").split("/")[0];
  return PAGES.includes(p) ? p : "notices";
}

// 주소 #/notices/{notice_id}/{탭} 에서 공고와 탭을 읽는다 (새로고침·링크 공유 시 같은 화면)
const NOTICE_TABS = ["conditions", "compare", "reviews", "history", "memories"];
function noticeFromHash() {
  const [page, id, tab] = location.hash.replace(/^#\/?/, "").split("/");
  if (page !== "notices") return {};
  return { noticeId: id && /^\d+$/.test(id) ? Number(id) : null, tab: NOTICE_TABS.includes(tab) ? tab : null };
}

// 보고 있는 공고·탭을 주소에 적는다. replaceState라 뒤로 가기 기록은 늘지 않는다
function syncHash() {
  if (state.page !== "notices" || !state.current) return;
  const want = `#/notices/${state.current.notice_id}/${state.tab}`;
  if (location.hash !== want) history.replaceState(null, "", want);
}

function setTab(name) {
  state.tab = NOTICE_TABS.includes(name) ? name : "conditions";
  document.querySelectorAll(".view-tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === state.tab));
  for (const t of NOTICE_TABS) $(`#tab-${t}`).hidden = t !== state.tab;
  syncHash();
}

async function showPage(page) {
  state.page = page;
  for (const p of PAGES) $(`#page-${p}`).hidden = p !== page;
  document.querySelectorAll(".page-tab").forEach((t) => {
    if (t.dataset.page === page) t.setAttribute("aria-current", "page");
    else t.removeAttribute("aria-current");
  });
  $("#notice-nav").hidden = page !== "notices";
  if (page === "notices") {
    const { noticeId, tab } = noticeFromHash();
    if (noticeId && noticeId !== state.current?.notice_id && state.notices.some((n) => n.notice_id === noticeId)) await selectNotice(noticeId);
    if (tab && tab !== state.tab) setTab(tab);
    syncHash();
  }
  if (page === "queue") renderQueue();
  if (page === "eval") await loadEvaluation();
  if (page === "crawl") await loadCrawl();
}

function goToCondition(noticeId, conditionId) {
  location.hash = "#/notices";
  setTab("conditions"); // 근거가 보이는 탭으로
  selectNotice(noticeId).then(() => {
    const run = runOf(state.current);
    const c = run?.conditions.find((x) => String(x.condition_id) === String(conditionId));
    if (c) selectCondition(c);
  });
}

function exampleBadge(source) {
  return source === "mock" ? el("span", { class: "chip warn", title: "이 화면의 API가 아직 없어 예시 데이터를 보여 줍니다" }, "예시 데이터") : null;
}

/* ------------------------------------------------------------------ */
/* 확인 목록: 모든 공고에서 사람이 볼 조건만 모은다                          */
/* ------------------------------------------------------------------ */

const QUEUE_FILTERS = {
  needs_review: { label: "확인 필요", test: (s) => s === "needs_review" },
  candidate: { label: "검토 전 AI 제안", test: (s) => s === "candidate" },
  open: { label: "둘 다", test: (s) => s === "needs_review" || s === "candidate" },
};

function queueItems(filter = state.queueFilter) {
  const items = [];
  for (const n of state.notices) {
    const run = runOf(n);
    if (!run) continue;
    run.conditions.forEach((c, i) => {
      const status = conditionStatus(c, run);
      if (QUEUE_FILTERS[filter].test(status)) items.push({ notice: n, run, c, i, status });
    });
  }
  // 확인 필요 먼저, 그다음 공고 순서
  return items.sort((a, b) => (a.status === "needs_review" ? 0 : 1) - (b.status === "needs_review" ? 0 : 1));
}

function updateQueueCount() {
  const n = queueItems("needs_review").length;
  const badge = $("#queue-count");
  badge.textContent = n;
  badge.hidden = n === 0;
}

function renderQueue() {
  updateQueueCount();
  const box = $("#queue-list");
  box.innerHTML = "";
  document.querySelectorAll(".queue-filter").forEach((b) => b.classList.toggle("active", b.dataset.filter === state.queueFilter));
  const items = queueItems();
  const noticeCount = new Set(items.map((x) => x.notice.notice_id)).size;
  const loading = state.prefetch ? ` (공고 읽기 결과 불러오는 중 ${state.prefetch.done}/${state.prefetch.total})` : "";
  $("#queue-summary").textContent = (items.length ? `공고 ${noticeCount}건 · 조건 ${items.length}개` : "") + loading;
  if (!items.length) {
    box.append(el("div", { class: "card compare-empty" }, state.queueFilter === "needs_review"
      ? "확인이 필요한 조건이 없습니다."
      : "남은 조건이 없습니다."));
    return;
  }
  state.queueIndex = Math.min(state.queueIndex, items.length - 1);
  const list = el("ul", { class: "card queue" });
  items.forEach(({ notice, run, c, i, status }, idx) => {
    const doc = notice.documents.find((d) => d.document_id === c.evidence.document_id);
    list.append(el("li", { class: `queue-row s-${status}${idx === state.queueIndex ? " focused" : ""}`, "data-idx": String(idx) }, [
      el("div", { class: "queue-main" }, [
        el("button", { type: "button", class: "queue-notice", title: "원문에서 보기" }, notice.title),
        el("div", { class: "queue-cond" }, [
          el("span", { class: "note-label" }, c.label || CONDITION_NAME[c.type] || c.type),
          el("span", { class: "queue-value" }, fmtValue(c)),
          el("span", { class: "note-state" }, STATUS_LABEL[status]),
        ]),
        c.review_reason ? el("p", { class: "note-why" }, c.review_reason) : null,
        el("p", { class: "queue-quote" }, `“${c.evidence.quote || ""}” — ${doc ? docLabel(doc) : "문서 없음"}${c.evidence.page ? ` ${c.evidence.page}쪽` : ""}`),
      ]),
      el("div", { class: "queue-actions" }, [
        linkBtn("원문 보기", "", () => goToCondition(notice.notice_id, c.condition_id)),
        linkBtn("맞음", "", () => quickVerify(c, run, notice)),
        linkBtn("틀림", "red", () => openReview(c, run, i + 1, notice)),
      ]),
    ]));
    list.lastChild.querySelector(".queue-notice").onclick = () => goToCondition(notice.notice_id, c.condition_id);
    list.lastChild.addEventListener("click", () => setQueueIndex(idx, false));
  });
  box.append(list);
}

/* 확인 목록 키보드: J/K 이동, Y 맞음, N 틀림, O 원문 보기. 어디서든 / 는 검색 */
function setQueueIndex(idx, scroll = true) {
  const rows = [...document.querySelectorAll(".queue-row")];
  if (!rows.length) return;
  state.queueIndex = Math.max(0, Math.min(idx, rows.length - 1));
  rows.forEach((r, i) => r.classList.toggle("focused", i === state.queueIndex));
  if (scroll) rows[state.queueIndex].scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function setupShortcuts() {
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const typing = e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable]");
    if (document.querySelector("dialog[open]") || typing) return; // 창이 열려 있으면 뒤 화면 단축키는 끔
    if (e.code === "Slash" && !e.shiftKey) { e.preventDefault(); $("#notice-search").focus(); return; }
    if (state.page !== "queue") return;
    const items = queueItems();
    if (!items.length) return;
    const cur = items[state.queueIndex];
    // 키 이름(e.key) 대신 자판 위치(e.code)로 본다: 한/영 상태와 상관없이 같은 자리 키가 동작
    const k = { KeyJ: "j", KeyK: "k", KeyY: "y", KeyN: "n", KeyO: "o", ArrowDown: "arrowdown", ArrowUp: "arrowup", Enter: "enter" }[e.code];
    if (!k) return;
    if (k === "j" || k === "arrowdown") { e.preventDefault(); setQueueIndex(state.queueIndex + 1); }
    else if (k === "k" || k === "arrowup") { e.preventDefault(); setQueueIndex(state.queueIndex - 1); }
    else if (k === "y") { e.preventDefault(); quickVerify(cur.c, cur.run, cur.notice); }
    else if (k === "n") { e.preventDefault(); openReview(cur.c, cur.run, cur.i + 1, cur.notice); }
    else if (k === "o" || k === "enter") { e.preventDefault(); goToCondition(cur.notice.notice_id, cur.c.condition_id); }
  });
}

/* ------------------------------------------------------------------ */
/* 성능 평가                                                            */
/* ------------------------------------------------------------------ */

const SET_INFO = {
  correction_rerun: { title: "교정에 쓴 공고 다시 읽기", note: "교정 지침을 만든 공고를 다시 읽은 결과. 지침이 제대로 적용되는지 확인용이라 성능 평가에 넣지 않습니다." },
  unseen: { title: "처음 보는 공고", note: "교정에 쓰지 않은 공고로 잰 결과. 실제 개선 효과는 이 값으로 판단합니다." },
};

const pct = (a, b) => (b ? (a / b) * 100 : 0);
const fmtPct = (a, b) => `${pct(a, b).toFixed(1).replace(/\.0$/, "")}%`;

async function loadEvaluation() {
  const box = $("#eval-body");
  box.innerHTML = "";
  box.append(el("div", { class: "card compare-empty" }, "불러오는 중…"));
  try {
    const { data, source } = await api.getEvaluation();
    renderEvaluation(data, source);
  } catch (e) {
    box.innerHTML = "";
    box.append(el("div", { class: "card compare-empty" }, "평가 결과를 불러오지 못했습니다."));
    showError(e);
  }
}

function renderEvaluation(ev, source) {
  const box = $("#eval-body");
  box.innerHTML = "";
  if (!ev) {
    box.append(el("div", { class: "card compare-empty" }, "아직 평가 결과가 없습니다."));
    return;
  }
  const head = $("#eval-head");
  head.innerHTML = "";
  head.append(el("p", { class: "muted" }, `${ev.label} · ${fmtTime(ev.created_at)} · 적용한 교정 지침 ${ev.memory_ids.length}개`));
  const badge = exampleBadge(source);
  if (badge || ev.is_example) head.append(el("span", { class: "chip warn" }, "예시 수치 — 실제 평가 데이터가 아닙니다"));

  // 두 묶음의 교정 전후 정확도: 한 축, 두 계열(교정 전 회색 / 교정 후 파랑)
  const summary = el("div", { class: "eval-grid" });
  for (const set of ev.sets) summary.append(evalSetCard(set));
  box.append(summary);

  // 조건 종류별 표 (그래프의 표 보기 겸)
  box.append(el("h2", { class: "section-title" }, "조건 종류별 정확도"));
  box.append(evalTypeTable(ev.sets));

  // 오류 유형별 개수 변화
  box.append(el("h2", { class: "section-title" }, "오류 유형별 개수"));
  box.append(evalErrorTable(ev.sets));

  const regs = ev.sets.flatMap((s) => (s.regressions || []).map((r) => ({ ...r, set_type: s.set_type })));
  box.append(el("h2", { class: "section-title" }, `교정 후 새로 틀린 조건 ${regs.length}건`));
  if (!regs.length) box.append(el("div", { class: "card compare-empty" }, "없음"));
  else {
    const ul = el("ul", { class: "card regressions" });
    for (const r of regs) ul.append(el("li", {}, [
      el("strong", {}, `${r.notice_title} · ${CONDITION_NAME[r.condition_type] || r.condition_type}`),
      el("p", { class: "muted" }, `${SET_INFO[r.set_type]?.title || r.set_type} — ${r.note}`),
    ]));
    box.append(ul);
  }
}

function evalSetCard(set) {
  const info = SET_INFO[set.set_type] || { title: set.set_type, note: "" };
  const diff = pct(set.after_correct, set.condition_count) - pct(set.before_correct, set.condition_count);
  const bars = el("div", { class: "bars", role: "img",
    "aria-label": `교정 전 ${fmtPct(set.before_correct, set.condition_count)}, 교정 후 ${fmtPct(set.after_correct, set.condition_count)}` }, [
    barRow("교정 전", "before", set.before_correct, set.condition_count),
    barRow("교정 후", "after", set.after_correct, set.condition_count),
  ]);
  return el("section", { class: `card eval-set ${set.set_type}` }, [
    el("div", { class: "eval-set-head" }, [
      el("h2", { class: "card-title" }, info.title),
      el("span", { class: "muted" }, `공고 ${set.notice_count}건 · 조건 ${set.condition_count}개`),
    ]),
    el("p", { class: "eval-hero" }, [
      el("span", { class: "hero-from" }, fmtPct(set.before_correct, set.condition_count)),
      el("span", { class: "hero-arrow" }, "→"),
      el("span", { class: "hero-to" }, fmtPct(set.after_correct, set.condition_count)),
      el("span", { class: `hero-diff ${diff >= 0 ? "up" : "down"}` }, `${diff >= 0 ? "+" : ""}${diff.toFixed(1)}%p`),
    ]),
    bars,
    el("p", { class: "eval-note" }, info.note),
  ]);
}

function barRow(label, kind, correct, total) {
  const row = el("div", { class: "bar-row", tabindex: "0", "data-tip": `${label}: ${correct}/${total}개 맞음 (${fmtPct(correct, total)})` }, [
    el("span", { class: "bar-label" }, label),
    el("span", { class: "bar-track" }, el("span", { class: `bar ${kind}`, style: `width:${pct(correct, total)}%` })),
    el("span", { class: "bar-value" }, `${correct}/${total}`),
  ]);
  return row;
}

function evalTypeTable(sets) {
  const types = [...new Set(sets.flatMap((s) => s.by_condition_type.map((t) => t.type)))];
  const table = el("table", { class: "card eval-table" });
  const thead = el("thead", {}, el("tr", {}, [
    el("th", { scope: "col" }, "조건"),
    ...sets.map((s) => el("th", { scope: "col", colspan: "2" }, SET_INFO[s.set_type]?.title || s.set_type)),
  ]));
  const sub = el("tr", { class: "sub" }, [el("th", { scope: "col" }, el("span", { class: "sr-only" }, "조건")), ...sets.flatMap(() => [el("th", {}, "교정 전"), el("th", {}, "교정 후")])]);
  thead.append(sub);
  const tbody = el("tbody");
  for (const t of types) {
    tbody.append(el("tr", {}, [
      el("th", { scope: "row" }, CONDITION_NAME[t] || t),
      ...sets.flatMap((s) => {
        const r = s.by_condition_type.find((x) => x.type === t);
        if (!r) return [el("td", {}, "-"), el("td", {}, "-")];
        const up = r.after_correct > r.before_correct, down = r.after_correct < r.before_correct;
        return [
          el("td", {}, `${fmtPct(r.before_correct, r.total)} (${r.before_correct}/${r.total})`),
          el("td", { class: up ? "up" : down ? "down" : "" }, `${fmtPct(r.after_correct, r.total)} (${r.after_correct}/${r.total})`),
        ];
      }),
    ]));
  }
  table.append(thead, tbody);
  return table;
}

function evalErrorTable(sets) {
  const keys = Object.keys(ERROR_LABEL).filter((k) => sets.some((s) => s.errors_before?.[k] || s.errors_after?.[k]));
  const table = el("table", { class: "card eval-table" });
  table.append(el("thead", {}, el("tr", {}, [
    el("th", { scope: "col" }, "오류 유형"),
    ...sets.map((s) => el("th", { scope: "col" }, `${SET_INFO[s.set_type]?.title || s.set_type} (교정 전 → 후)`)),
  ])));
  const tbody = el("tbody");
  for (const k of keys) {
    tbody.append(el("tr", {}, [
      el("th", { scope: "row" }, [ERROR_LABEL[k], el("small", {}, k)]),
      ...sets.map((s) => {
        const b = s.errors_before?.[k] || 0, a = s.errors_after?.[k] || 0;
        return el("td", { class: a < b ? "up" : a > b ? "down" : "" }, `${b}건 → ${a}건`);
      }),
    ]));
  }
  table.append(tbody);
  return table;
}

/* ------------------------------------------------------------------ */
/* 수집 현황                                                            */
/* ------------------------------------------------------------------ */

const CRAWL_STATUS = { queued: "대기", running: "수집 중", completed: "완료", retry_wait: "재시도 대기", failed: "실패" };
const CRAWL_STAGE = { connect: "접속", fetch_body: "본문 받기", download_file: "첨부 받기", extract_text: "글자 추출" };

async function loadCrawl() {
  const box = $("#crawl-body");
  box.innerHTML = "";
  box.append(el("div", { class: "card compare-empty" }, "불러오는 중…"));
  try {
    const [sources, runs, failures] = await Promise.all([api.listSources(), api.listCrawlRuns(), api.listCrawlFailures()]);
    renderCrawl(sources, runs, failures);
  } catch (e) {
    box.innerHTML = "";
    box.append(el("div", { class: "card compare-empty" }, "수집 현황을 불러오지 못했습니다."));
    showError(e);
  }
}

function renderCrawl(sources, runs, failures) {
  const box = $("#crawl-body");
  box.innerHTML = "";
  const head = $("#crawl-head");
  head.innerHTML = "";
  head.append(el("span", { class: "muted" }, "출처별 수집 상태와 실패 기록"));
  const anyMock = [sources, runs, failures].some((x) => x.source === "mock");
  if (anyMock) head.append(el("span", { class: "chip warn" }, "예시 데이터 — 수집 현황 API 준비 전"));

  const srcName = (id) => {
    const s = sources.data.find((x) => x.source_id === id);
    return s ? `${s.organization_name} · ${s.board_name}` : `출처 #${id}`;
  };

  const grid = el("div", { class: "source-grid" });
  for (const s of sources.data) {
    const r = s.last_run;
    const robots = s.robots_allowed == null ? "robots 확인 전" : s.robots_allowed ? "robots 허용" : "robots 금지";
    grid.append(el("section", { class: `card source ${s.is_active ? "" : "inactive"}` }, [
      el("div", { class: "source-head" }, [
        el("h2", { class: "card-title" }, `${s.organization_name} · ${s.board_name}`),
        el("span", { class: `chip ${s.is_active ? "ok" : ""}` }, s.is_active ? "수집 중" : "수집 꺼짐"),
      ]),
      el("p", { class: "muted small-url" }, s.list_url),
      el("p", { class: `muted ${s.robots_allowed === false ? "bad" : ""}` }, robots),
      r ? el("div", { class: "source-stats" }, [
        stat("마지막 수집", fmtTime(r.started_at)),
        stat("상태", CRAWL_STATUS[r.status] || r.status, `s-${r.status === "completed" ? "completed" : r.status === "failed" ? "failed" : "running"}`),
        stat("찾은 공고", r.found_count ?? "-"),
        stat("새 공고", r.new_count),
        stat("수정된 공고", r.changed_count),
        stat("실패", r.failed_count, r.failed_count ? "s-failed" : ""),
      ]) : el("p", { class: "muted" }, "아직 수집한 적 없음"),
    ]));
  }
  box.append(grid);

  box.append(el("h2", { class: "section-title" }, "최근 수집 실행"));
  const t = el("table", { class: "card eval-table crawl-table" });
  t.append(el("thead", {}, el("tr", {}, ["실행", "출처", "시작", "걸린 시간", "상태", "찾음", "새 공고", "수정", "실패"].map((h) => el("th", { scope: "col" }, h)))));
  const tb = el("tbody");
  for (const r of runs.data) {
    tb.append(el("tr", {}, [
      el("td", {}, `#${r.crawl_run_id}`),
      el("td", {}, srcName(r.source_id)),
      el("td", {}, fmtTime(r.started_at)),
      el("td", {}, duration(r.started_at, r.finished_at)),
      el("td", { class: `status-cell s-${r.status === "completed" ? "completed" : r.status === "failed" ? "failed" : "running"}` }, CRAWL_STATUS[r.status] || r.status),
      el("td", {}, r.found_count ?? "-"),
      el("td", {}, r.new_count),
      el("td", {}, r.changed_count),
      el("td", { class: r.failed_count ? "down" : "" }, r.failed_count),
    ]));
  }
  t.append(tb);
  box.append(t);

  box.append(el("h2", { class: "section-title" }, `수집 실패 ${failures.data.length}건`));
  if (!failures.data.length) box.append(el("div", { class: "card compare-empty" }, "없음"));
  else {
    const ul = el("ul", { class: "card failures" });
    for (const f of failures.data) {
      ul.append(el("li", {}, [
        el("div", { class: "failure-top" }, [
          el("span", { class: "chip bad" }, CRAWL_STAGE[f.stage] || f.stage),
          el("strong", {}, f.target_title || (f.stage === "connect" ? "게시판 접속" : f.target_url || "대상 없음")),
          el("span", { class: "muted" }, `${fmtTime(f.failed_at)} · 실행 #${f.crawl_run_id ?? "-"}`),
        ]),
        el("p", {}, f.reason),
      ]));
    }
    box.append(ul);
  }
}

function stat(label, value, cls = "") {
  return el("div", { class: `stat ${cls}` }, [el("span", { class: "stat-label" }, label), el("span", { class: "stat-value" }, String(value))]);
}

function duration(a, b) {
  if (!a || !b) return "-";
  const s = Math.round((new Date(b) - new Date(a)) / 1000);
  return s >= 60 ? `${Math.floor(s / 60)}분 ${s % 60}초` : `${s}초`;
}

/* 막대 위 툴팁 (마우스·키보드 포커스) */
function setupTooltip() {
  const tip = el("div", { class: "tooltip", role: "tooltip" });
  tip.hidden = true;
  document.body.append(tip);
  const show = (e) => {
    const t = e.target.closest("[data-tip]");
    if (!t) { tip.hidden = true; return; }
    tip.textContent = t.dataset.tip;
    tip.hidden = false;
    const r = t.getBoundingClientRect();
    tip.style.left = `${Math.min(window.innerWidth - tip.offsetWidth - 8, r.left + r.width / 2 - tip.offsetWidth / 2)}px`;
    tip.style.top = `${r.top - tip.offsetHeight - 8 + window.scrollY}px`;
  };
  document.addEventListener("mouseover", show);
  document.addEventListener("focusin", show);
  document.addEventListener("mouseout", (e) => { if (e.target.closest("[data-tip]")) tip.hidden = true; });
  document.addEventListener("focusout", () => (tip.hidden = true));
}

/* ------------------------------------------------------------------ */
/* 오류·연결 상태 표시                                                    */
/* ------------------------------------------------------------------ */

function showError(e) {
  if (e.network) {
    showBanner(`API(${API_BASE})에 연결하지 못했습니다. 서비스 백엔드가 켜져 있는지, 이 화면을 http://localhost 주소로 열었는지 확인하세요.`);
    return;
  }
  if (e instanceof ApiError) {
    toast(`${e.message}${e.code ? ` (${e.code})` : ""}`);
    if (e.details.length) console.warn("API 오류 상세:", e.details);
    return;
  }
  console.error(e);
  toast("처리 중 오류가 났습니다");
}

function showBanner(msg) {
  const b = $("#banner");
  b.querySelector("span").textContent = msg;
  b.hidden = false;
}

function setMode(text, cls) {
  const mode = $("#data-mode");
  mode.textContent = text;
  mode.className = `data-mode ${cls || ""}`;
}

/* ------------------------------------------------------------------ */
/* 작은 도구들                                                          */
/* ------------------------------------------------------------------ */

function $(s) { return document.querySelector(s); }
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  for (const ch of [].concat(children)) {
    if (ch == null) continue;
    node.append(typeof ch === "string" ? document.createTextNode(ch) : ch);
  }
  return node;
}
function linkBtn(text, cls, onClick) { const b = el("button", { class: `link-btn ${cls}`, type: "button" }, text); b.onclick = onClick; return b; }
function escapeHtml(s) { return s.replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m])); }

// 신청 기간의 날짜 하나: "2026-11-28 18:00" → 11월 28일 18:00, "2026-11-28" → 11월 28일
function fmtPoint(v) {
  const { date, time } = splitDeadline(v);
  if (!date) return v ? String(v) : "-";
  return time ? `${fmtDay(date)} ${time}` : fmtDay(date);
}
// 날짜만 있는 값("2026-11-03")은 시간대 영향 없이 그대로 읽는다
function fmtDay(v) {
  if (!v) return "-";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v);
  if (m) return `${Number(m[2])}월 ${Number(m[3])}일`;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : `${d.getMonth() + 1}월 ${d.getDate()}일`;
}
function fmtTime(v) {
  if (!v) return "-";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return v;
  return `${d.getMonth() + 1}월 ${d.getDate()}일 ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
// 게시일: 날짜·시각 / 날짜만 / 모름(null)
function fmtPosted(n) {
  if (!n.posted_at) return n.posted_raw || "게시일 미상";
  return /T/.test(n.posted_at) ? fmtTime(n.posted_at) : fmtDay(n.posted_at);
}
function won(n) { return n >= 10000 && n % 10000 === 0 ? `${n / 10000}만 원` : `${n.toLocaleString()}원`; }
function fmtValue(c) {
  const v = c.value;
  if (v == null) return "값 없음";
  try {
    switch (c.type) {
      case "age": return `만 ${v.min}~${v.max}세`;
      case "period": return v.start ? `${fmtPoint(v.start)} ~ ${fmtPoint(v.end)}` : `${fmtPoint(v.end)}까지`;
      case "income": return [`청년가구 ${v.youth_household}`, `원가구 ${v.origin_household}`, v.exclude && `${v.exclude} 제외`].filter(Boolean).join(", ");
      case "benefit":
        if (v.monthly) return `월 ${won(v.monthly)}, 최장 ${v.months}개월`;
        return `본인 ${won(v.self)} + 시 ${won(v.city)}, ${v.years}년`;
    }
  } catch (e) { /* 모양이 예상과 다르면 아래로 */ }
  return typeof v === "string" ? v : JSON.stringify(v);
}
function fmtScope(scope) {
  const entries = Object.entries(scope || {}).filter(([, v]) => v != null && !(Array.isArray(v) && !v.length));
  if (!entries.length) return "제한 없음";
  return entries.map(([k, v]) => {
    const vals = [].concat(v).map((x) => (k === "condition_types" ? CONDITION_NAME[x] || x : x));
    return `${SCOPE_LABEL[k] || k} ${vals.join(", ")}`;
  }).join(" / ");
}
function fmtValidation(val) {
  if (!val) return "검증 전";
  if (typeof val.regression_passed === "boolean") {
    const n = val.checked_case_ids?.length;
    return `회귀 검사 ${val.regression_passed ? "통과" : "실패"}${n ? ` (${n}건)` : ""}`;
  }
  return "검증 결과 있음";
}
let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 2600);
}

/* ------------------------------------------------------------------ */
/* 시작                                                                 */
/* ------------------------------------------------------------------ */

async function loadNotices() {
  try {
    state.notices = await api.listNotices();
    if (API_BASE) setMode(`API 연결 · ${API_BASE.replace(/^https?:\/\//, "")}`, "live");
  } catch (e) {
    showError(e);
    state.apiFailed = true;
    state.notices = structuredClone(MOCK_NOTICES);
    setMode("API 연결 실패 · 예시 데이터", "fail");
  }
}

// 목록의 상태 점·확인 목록을 위해 읽기 결과를 미리 불러온다.
// 공고가 수백 건이어도 서버에 한꺼번에 몰리지 않게 동시에 6건까지만 요청한다.
async function prefetchRuns() {
  const todo = state.notices.filter((n) => !state.runs.has(n.notice_id));
  state.prefetch = { done: state.notices.length - todo.length, total: state.notices.length };
  let next = 0;
  const worker = async () => {
    while (next < todo.length) {
      const n = todo[next++];
      if (!state.runs.has(n.notice_id)) await loadRun(n);
      state.prefetch.done++;
      if (state.prefetch.done % 10 === 0 || state.prefetch.done === state.prefetch.total) {
        updateQueueCount();
        renderNoticeList();
        if (state.page === "queue") renderQueue();
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(6, todo.length) }, worker));
  state.prefetch = null;
  updateQueueCount();
  renderNoticeList();
  if (state.page === "queue") renderQueue();
}

document.addEventListener("DOMContentLoaded", async () => {
  setMode(API_BASE ? "API 연결 중…" : "예시 데이터");

  document.querySelectorAll(".view-tab").forEach((t) => {
    t.onclick = () => setTab(t.dataset.tab);
  });
  $("#run-btn").onclick = startReading;
  $("#banner-close").onclick = () => ($("#banner").hidden = true);
  // 연결 실패 후 서버를 켰으면, 보던 화면(주소) 그대로 다시 불러온다
  $("#banner-retry").onclick = () => location.reload();

  // 검색: 입력할 때마다 목록을 거르고, Enter를 누르면 첫 번째 결과를 연다
  $("#notice-search").addEventListener("input", (e) => {
    state.query = e.target.value;
    if (state.page !== "notices") location.hash = "#/notices";
    renderNoticeList();
  });
  $("#search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const first = filteredNotices()[0];
    if (first) {
      if (state.page !== "notices") location.hash = "#/notices";
      selectNotice(first.notice_id);
    }
  });

  // 다크 모드: 버튼으로 바꾸고 고른 값을 기억한다. 고른 적 없으면 기기 설정이 바뀔 때 따라간다
  const themeBtn = $("#theme-btn");
  const paintThemeBtn = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    themeBtn.setAttribute("aria-label", dark ? "라이트 모드로 바꾸기" : "다크 모드로 바꾸기");
    themeBtn.setAttribute("aria-pressed", String(dark));
  };
  themeBtn.onclick = () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("morph-theme", next); } catch (e) {}
    paintThemeBtn();
  };
  window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change", (e) => {
    let saved = null;
    try { saved = localStorage.getItem("morph-theme"); } catch (err) {}
    if (saved) return;
    document.documentElement.dataset.theme = e.matches ? "dark" : "light";
    paintThemeBtn();
  });
  paintThemeBtn();

  // 사용 안내: 처음 온 사람에게만 작은 버튼을 보여 주고, ? 버튼·? 키로 언제든 연다
  const openHelp = () => {
    $("#help-dialog").showModal();
    $("#help-hint").hidden = true;
    try { localStorage.setItem("morph-help-seen", "1"); } catch (e) {}
  };
  $("#help-btn").onclick = openHelp;
  $("#help-hint").onclick = openHelp;
  $("#help-close").onclick = () => $("#help-dialog").close();
  $("#help-dialog").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });
  try { $("#help-hint").hidden = localStorage.getItem("morph-help-seen") === "1"; } catch (e) {}
  document.addEventListener("keydown", (e) => {
    const typing = e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable]");
    if (e.code === "Slash" && e.shiftKey && !typing && !document.querySelector("dialog[open]")) { e.preventDefault(); openHelp(); }
  });

  // 전체 공고 목록
  document.querySelectorAll(".panel-filter").forEach((b) => {
    b.onclick = () => { state.panelFilter = b.dataset.filter; renderNoticePanel(); };
  });
  $("#panel-search").addEventListener("input", (e) => {
    state.query = e.target.value;
    $("#notice-search").value = state.query;
    renderNoticeList();
  });
  $("#panel-close").onclick = () => $("#notice-panel").close();
  $("#notice-panel").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });

  // 페이지 이동과 확인 목록 거르기
  window.addEventListener("hashchange", () => showPage(currentPageFromHash()));
  document.querySelectorAll(".queue-filter").forEach((b) => {
    b.onclick = () => { state.queueFilter = b.dataset.filter; state.queueIndex = 0; renderQueue(); };
  });
  setupTooltip();
  setupShortcuts();
  setupQuotePicker();
  setupDeadlineFields();
  $("#review-dialog").addEventListener("close", (e) => {
    if (e.target.returnValue === "submit") submitReview(new FormData($("#review-form")));
  });
  $("#memory-filter").onchange = (e) => { state.memoryFilter = e.target.value; loadMemories(); };

  loadStoredReviews();
  await loadNotices();
  updateQueueCount();
  renderNoticeList();
  // 시작 화면을 먼저 정해 둔다. 안 그러면 공고를 여는 순간 주소가 공고 화면으로 덮어써진다
  state.page = currentPageFromHash();
  const fromHash = noticeFromHash();
  if (fromHash.tab) setTab(fromHash.tab);
  const first = state.notices.find((n) => n.notice_id === fromHash.noticeId) || state.notices[0];
  if (first) await selectNotice(first.notice_id);
  else $("#empty-state").textContent = "공고가 없습니다. 수집 프로그램이 공고를 넣었는지, 개발용 가상 공고(sample_notices.sql)를 넣었는지 확인하세요.";
  await showPage(currentPageFromHash());
  loadMemories();
  prefetchRuns();
});
