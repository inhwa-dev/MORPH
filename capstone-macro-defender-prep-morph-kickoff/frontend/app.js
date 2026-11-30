/*
 * MORPH 사용자 화면 (역할 1)
 *
 * 지금은 docs/handoff.md 형식을 따른 예시 데이터로 동작한다.
 * 백엔드(역할 4) API가 나오면 API_BASE에 주소를 넣으면 같은 화면이 실제 데이터로 바뀐다.
 * 함수 이름은 docs/interface_rules.md 의 startReading / renderNotice / submitReview 를 따른다.
 */

const API_BASE = null; // 예: "http://localhost:8000"

/* ------------------------------------------------------------------ */
/* 예시 데이터 (모두 개발용 가상 공고)                                   */
/* ------------------------------------------------------------------ */

const MOCK_NOTICES = [
  {
    source_id: "demo-board",
    notice_id: "demo-notice-001",
    notice_version_id: "demo-notice-001-v1",
    title: "2026년 청년 월세 한시 특별지원 2차 모집",
    agency: "서울특별시 (가상)",
    posted_at: "2026-11-10T09:00:00+09:00",
    collected_at: "2026-11-12T03:00:00+09:00",
    url: "https://example.org/demo-board/001",
    is_demo: true,
    documents: [
      {
        document_id: "body-001",
        document_type: "html",
        label: "본문",
        text:
          "2026년 청년 월세 한시 특별지원 2차 모집 공고\n\n" +
          "1. 지원 내용\n월 최대 20만 원, 최장 12개월 지원합니다.\n\n" +
          "2. 신청 대상\n신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다.\n" +
          "서울시에 주민등록을 두고 부모와 따로 거주하는 무주택 청년이어야 합니다.\n\n" +
          "3. 신청 기간\n2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00\n\n" +
          "4. 소득 기준\n세부 소득 기준은 첨부파일을 확인하시기 바랍니다.",
      },
      {
        document_id: "att-001",
        document_type: "pdf",
        label: "첨부 · 소득기준표.pdf",
        text:
          "[2쪽] 소득 기준\n" +
          "청년가구 소득: 기준 중위소득 60% 이하\n" +
          "원가구 소득: 기준 중위소득 100% 이하\n" +
          "단, 국민기초생활보장 주거급여 수급자는 지원 대상에서 제외합니다.",
      },
    ],
  },
  {
    source_id: "demo-board",
    notice_id: "demo-notice-002",
    notice_version_id: "demo-notice-002-v1",
    title: "청년 자산형성 통장 신규 참여자 모집",
    agency: "서울특별시 (가상)",
    posted_at: "2026-11-03T09:00:00+09:00",
    collected_at: "2026-11-12T03:00:00+09:00",
    url: "https://example.org/demo-board/002",
    is_demo: true,
    documents: [
      {
        document_id: "body-002",
        document_type: "html",
        label: "본문",
        text:
          "청년 자산형성 통장 신규 참여자 모집\n\n" +
          "본인이 매월 저축하면 같은 금액을 서울시가 추가 적립합니다.\n\n" +
          "| 구분 | 본인 저축 | 시 적립 | 기간 |\n" +
          "| 일반형 | 10만 원 | 10만 원 | 3년 |\n" +
          "| 확대형 | 15만 원 | 15만 원 | 2년 |\n\n" +
          "신청 대상: 서울 거주 만 18세 이상 34세 이하 근로 청년\n" +
          "신청 기간: 2026. 11. 3. ~ 2026. 11. 21.",
      },
    ],
  },
];

// 실행 결과: before = 교정 기억 없이 읽은 결과, after = 기억 적용 후 다시 읽은 결과
const MOCK_RUNS = {
  "demo-notice-001-v1": {
    before: {
      run_id: "demo-run-001",
      status: "needs_review",
      applied_memory_ids: [],
      conditions: [
        {
          condition_id: "condition-age-001", type: "age", label: "나이",
          value: { min: 19, max: 34 }, base_date: null,
          evidence: { document_id: "body-001", page: null, quote: "만 19세 이상 34세 이하입니다." },
          status: "candidate",
        },
        {
          condition_id: "condition-period-001", type: "period", label: "신청 기간",
          value: { start: "2026-11-17T10:00+09:00", end: "2026-11-28T18:00+09:00" }, base_date: null,
          evidence: { document_id: "body-001", page: null, quote: "2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00" },
          status: "verified",
        },
        {
          condition_id: "condition-income-001", type: "income", label: "소득",
          value: { youth_household: "중위 60% 이하", origin_household: "중위 100% 이하" }, base_date: null,
          evidence: { document_id: "att-001", page: 2, quote: "청년가구 소득: 기준 중위소득 60% 이하" },
          status: "candidate",
        },
        {
          condition_id: "condition-benefit-001", type: "benefit", label: "지원 내용",
          value: { monthly: 200000, months: 12 }, base_date: null,
          evidence: { document_id: "body-001", page: null, quote: "월 최대 20만 원, 최장 12개월 지원합니다." },
          status: "verified",
        },
      ],
    },
    after: {
      run_id: "demo-run-002",
      status: "completed",
      applied_memory_ids: ["memory-age-base-date-001"],
      conditions: [
        {
          condition_id: "condition-age-001", type: "age", label: "나이",
          value: { min: 19, max: 34 }, base_date: "notice_date",
          evidence: { document_id: "body-001", page: null, quote: "신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다." },
          status: "verified",
        },
        {
          condition_id: "condition-period-001", type: "period", label: "신청 기간",
          value: { start: "2026-11-17T10:00+09:00", end: "2026-11-28T18:00+09:00" }, base_date: null,
          evidence: { document_id: "body-001", page: null, quote: "2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00" },
          status: "verified",
        },
        {
          condition_id: "condition-income-001", type: "income", label: "소득",
          value: { youth_household: "중위 60% 이하", origin_household: "중위 100% 이하", exclude: "주거급여 수급자" }, base_date: null,
          evidence: { document_id: "att-001", page: 2, quote: "단, 국민기초생활보장 주거급여 수급자는 지원 대상에서 제외합니다." },
          status: "needs_review",
          review_reason: "교정 지침 미검증",
        },
        {
          condition_id: "condition-benefit-001", type: "benefit", label: "지원 내용",
          value: { monthly: 200000, months: 12 }, base_date: null,
          evidence: { document_id: "body-001", page: null, quote: "월 최대 20만 원, 최장 12개월 지원합니다." },
          status: "verified",
        },
      ],
    },
    memories: [
      {
        memory_id: "memory-age-base-date-001", version: 1, status: "verified",
        error_type: "MISSING_BASE_DATE",
        instruction: "연령 조건을 읽을 때 해당 문장의 기준일 표현을 함께 찾아 근거에 포함한다.",
        scope: { source_ids: ["demo-board"], document_types: ["html"], condition_types: ["age"], structure_type: "paragraph" },
        validation: { checked_case_ids: ["development-case-001"], regression_passed: true },
      },
    ],
  },
  "demo-notice-002-v1": {
    before: {
      run_id: "demo-run-003",
      status: "needs_review",
      applied_memory_ids: [],
      conditions: [
        {
          condition_id: "condition-saving-002", type: "benefit", label: "적립 (확대형)",
          value: { self: 150000, city: 150000, years: 3 }, base_date: null,
          evidence: { document_id: "body-002", page: null, quote: "| 확대형 | 15만 원 | 15만 원 | 3년 |" },
          status: "candidate",
        },
        {
          condition_id: "condition-age-002", type: "age", label: "나이",
          value: { min: 18, max: 34 }, base_date: null,
          evidence: { document_id: "body-002", page: null, quote: "서울 거주 만 18세 이상 34세 이하 근로 청년" },
          status: "needs_review",
          review_reason: "원문에 기준일 표현 없음",
        },
        {
          condition_id: "condition-period-002", type: "period", label: "신청 기간",
          value: { start: "2026-11-03", end: "2026-11-21" }, base_date: null,
          evidence: { document_id: "body-002", page: null, quote: "2026. 11. 3. ~ 2026. 11. 21." },
          status: "verified",
        },
      ],
    },
    after: null,
    memories: [],
  },
};

/* ------------------------------------------------------------------ */
/* API 층: 백엔드가 생기면 이 부분만 실제 호출로 바뀐다                   */
/* ------------------------------------------------------------------ */

const api = {
  async listNotices() {
    if (API_BASE) return (await fetch(`${API_BASE}/notices`)).json();
    return structuredClone(MOCK_NOTICES);
  },
  async getRun(noticeVersionId) {
    if (API_BASE) return (await fetch(`${API_BASE}/notices/${noticeVersionId}/runs/latest`)).json();
    return structuredClone(MOCK_RUNS[noticeVersionId] || null);
  },
  async startReading(request) {
    if (API_BASE) {
      const res = await fetch(`${API_BASE}/runs`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request),
      });
      return res.json();
    }
    await sleep(700);
    return { run_id: `demo-run-${Date.now()}`, status: "queued" };
  },
  async submitReview(review) {
    if (API_BASE) {
      const res = await fetch(`${API_BASE}/reviews`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(review),
      });
      return res.json();
    }
    await sleep(300);
    return { ok: true, review_id: `review-${Date.now()}` };
  },
};

/* ------------------------------------------------------------------ */
/* 상태                                                                 */
/* ------------------------------------------------------------------ */

const state = {
  notices: [],
  current: null,   // 선택한 공고
  run: null,       // { before, after, memories }
  view: "before",  // 화면에 보이는 실행 (before | after)
  selectedConditionId: null,
  docId: null,
  reviews: [],     // 이번 세션에서 저장한 검토
  reviewTarget: null,
  query: "",       // 공고 검색어
};

const STATUS_LABEL = {
  queued: "대기 중", running: "읽는 중", completed: "읽기 완료", needs_review: "확인 필요",
  failed: "실패", stopped: "중지됨", candidate: "AI 제안", verified: "확인됨",
  rejected: "틀림", retired: "사용 중지",
};
const ERROR_LABEL = {
  MISSING_BASE_DATE: "기준일 누락", WRONG_TABLE_VALUE: "표 값 오류",
  MISSING_EXCEPTION: "예외 조건 누락", EVIDENCE_MISMATCH: "근거 불일치",
  MISSING_BODY: "본문 누락", MISSING_ATTACHMENT: "첨부 누락", UNKNOWN: "기타",
};
const BASE_DATE_LABEL = { notice_date: "공고일 기준", apply_date: "신청일 기준" };

/* ------------------------------------------------------------------ */
/* 렌더링                                                               */
/* ------------------------------------------------------------------ */

// 제목, 기관, 원문(본문·첨부)에서 검색어를 찾는다. 공백으로 나눈 단어가 모두 들어 있어야 한다.
function filteredNotices() {
  const words = state.query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return state.notices;
  return state.notices.filter((n) => {
    const hay = [n.title, n.agency, ...n.documents.map((d) => d.text)].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

function renderNoticeList() {
  const ul = $("#notice-list");
  ul.innerHTML = "";
  const list = filteredNotices();
  if (!list.length) {
    ul.append(el("li", { class: "empty-result" }, `‘${state.query.trim()}’ 검색 결과 없음`));
    return;
  }
  for (const n of list) {
    const run = MOCK_RUNS[n.notice_version_id];
    const status = run ? (run.after || run.before).status : "queued";
    const b = el("button", { type: "button", class: `s-${status}`, title: `${STATUS_LABEL[status]} · ${fmtDay(n.posted_at)} 게시` }, [
      el("span", { class: "dot" }),
      n.title,
    ]);
    if (n.notice_version_id === state.current?.notice_version_id) b.setAttribute("aria-current", "true");
    b.onclick = () => selectNotice(n.notice_version_id);
    ul.append(el("li", {}, b));
  }
}

async function selectNotice(noticeVersionId) {
  state.current = state.notices.find((n) => n.notice_version_id === noticeVersionId);
  state.run = await api.getRun(noticeVersionId);
  state.view = state.run?.after ? "after" : "before";
  state.selectedConditionId = null;
  state.docId = state.current.documents[0].document_id;
  renderNoticeList();
  renderNotice();
}

function currentRun() {
  if (!state.run) return null;
  return state.run[state.view] || state.run.before;
}

function renderNotice() {
  const n = state.current;
  $("#empty-state").hidden = true;
  $("#notice-view").hidden = false;

  const meta = $("#notice-meta");
  meta.innerHTML = "";
  meta.append(`${n.agency}, ${fmtDay(n.posted_at)} 게시`);
  if (n.is_demo) meta.append(el("span", { class: "demo" }, "가상 공고"));
  $("#notice-title").textContent = n.title;

  const run = currentRun();
  const st = $("#run-status");
  st.innerHTML = "";
  if (run) st.append(el("b", { class: `s-${run.status}` }, STATUS_LABEL[run.status]), ` ${fmtTime(n.collected_at)} 수집본`);
  else st.textContent = "미실행";

  renderDocTabs();
  renderConditions();
  renderSource();
  renderCompare();
  renderReviews();
}

function renderDocTabs() {
  const box = $("#doc-tabs");
  box.innerHTML = "";
  box.setAttribute("role", "tablist");
  for (const d of state.current.documents) {
    const t = el("button", { type: "button", class: "doc-tab", role: "tab", "aria-selected": String(d.document_id === state.docId) },
      [d.label.replace(/^첨부 · /, ""), el("small", {}, d.document_type.toUpperCase())]);
    t.onclick = () => { state.docId = d.document_id; state.selectedConditionId = null; renderDocTabs(); renderConditions(); renderSource(); };
    box.append(t);
  }
}

function renderConditions() {
  const box = $("#condition-list");
  box.innerHTML = "";
  const run = currentRun();
  if (!run) { box.append(el("li", { class: "note" }, "읽은 조건 없음")); return; }

  $("#applied-memory").textContent = run.applied_memory_ids.length
    ? `조건 ${run.conditions.length}개 · 교정 기억 ${run.applied_memory_ids.length}개 적용`
    : `조건 ${run.conditions.length}개 · 교정 기억 없음`;

  run.conditions.forEach((c, i) => {
    const doc = state.current.documents.find((d) => d.document_id === c.evidence.document_id);
    const quoteFound = doc && doc.text.includes(c.evidence.quote);
    const reviewed = state.reviews.find((r) => r.condition_id === c.condition_id && r.run_id === run.run_id);
    const status = reviewed ? reviewed.status : c.status;
    const where = c.evidence.document_id === state.docId ? "" : ` (${doc?.label.replace(/^첨부 · /, "")}${c.evidence.page ? ` ${c.evidence.page}쪽` : ""})`;

    const li = el("li", { class: `note s-${status} ${state.selectedConditionId === c.condition_id ? "active" : ""}`, tabindex: "0" }, [
      el("div", { class: "note-top" }, [
        el("span", { class: "note-num" }, String(i + 1)),
        el("span", { class: "note-label" }, c.label || c.type),
        el("span", { class: "note-state" }, STATUS_LABEL[status]),
      ]),
      el("p", { class: "note-value" }, fmtValue(c)),
      baseDateLine(c),
      where ? el("p", { class: "note-sub" }, `근거${where}`) : null,
      quoteFound ? null : el("p", { class: "note-warn" }, "근거 문장이 원문에 없음"),
      c.review_reason ? el("p", { class: "note-why" }, `검토 필요: ${c.review_reason}`) : null,
      reviewed ? el("p", { class: "note-mine" }, reviewed.verdict === "correct" ? "확인: 맞음" : `수정: ${ERROR_LABEL[reviewed.error_type]} — ${reviewed.reason}`) : null,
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
  state.docId = c.evidence.document_id;
  renderDocTabs();
  renderConditions();
  renderSource();
  const m = $(`.sheet mark[data-cid="${c.condition_id}"]`);
  if (m) m.scrollIntoView({ block: "center", behavior: "smooth" });
}

function renderSource() {
  const doc = state.current.documents.find((d) => d.document_id === state.docId);
  const box = $("#source-text");
  box.innerHTML = "";
  if (!doc) return;

  // 이 문서에 근거가 있는 조건마다 형광펜과 각주 번호를 단다
  const run = currentRun();
  let html = escapeHtml(doc.text);
  (run?.conditions || []).forEach((c, i) => {
    if (c.evidence.document_id !== doc.document_id) return;
    const eq = escapeHtml(c.evidence.quote);
    if (!html.includes(eq)) return;
    const reviewed = state.reviews.find((r) => r.condition_id === c.condition_id && r.run_id === run.run_id);
    const status = reviewed ? reviewed.status : c.status;
    const cls = [status === "needs_review" ? "review" : "", state.selectedConditionId === c.condition_id ? "active" : ""].join(" ");
    html = html.replace(eq, `<mark data-cid="${c.condition_id}" class="${cls}">${eq}<sup>${i + 1}</sup></mark>`);
  });
  box.innerHTML = html;
  box.querySelectorAll("mark").forEach((m) => {
    m.onclick = () => selectCondition(run.conditions.find((c) => c.condition_id === m.dataset.cid));
  });
}

function renderCompare() {
  const box = $("#compare-body");
  box.innerHTML = "";
  const r = state.run;
  if (!r?.after) {
    box.append(el("div", { class: "card compare-empty" },
      "교정 후 결과 없음. 조건에서 ‘틀림’으로 수정 내용을 남기면 검증 후 다시 읽은 결과가 표시됩니다."));
    return;
  }

  for (const m of r.memories) {
    const s = m.scope;
    box.append(el("div", { class: "card memory-slip" }, [
      el("span", { class: "tag" }, "교정 기억"),
      el("blockquote", {}, m.instruction),
      el("p", { class: "scope" }, `오류 ${ERROR_LABEL[m.error_type]} · 적용 범위 ${s.source_ids.join(", ")} / ${s.document_types.join(", ").toUpperCase()} / ${s.condition_types.map(conditionName).join(", ")}`),
      el("p", { class: "scope" }, `회귀 검사 ${m.validation.regression_passed ? "통과" : "실패"} (${m.validation.checked_case_ids.length}건)`),
    ]));
  }

  const ul = el("ol", { class: "card corrections" });
  let fixed = 0;
  for (const b of r.before.conditions) {
    const a = r.after.conditions.find((x) => x.condition_id === b.condition_id);
    const changed = a && JSON.stringify([a.value, a.base_date]) !== JSON.stringify([b.value, b.base_date]);
    if (a && b.status !== "verified" && a.status === "verified") fixed++;
    const shown = a || b;
    ul.append(el("li", { class: `corr s-${shown.status}` }, [
      el("div", { class: "corr-label" }, [b.label || b.type, el("small", {}, STATUS_LABEL[shown.status])]),
      el("div", { class: "corr-body" }, changed
        ? [el("span", { class: "corr-before" }, describe(b)), el("span", { class: "corr-after" }, describe(a)), el("span", { class: "corr-quote" }, `“${a.evidence.quote}”`)]
        : [el("span", { class: "corr-same" }, describe(shown))]),
    ]));
  }
  box.append(ul);
  box.append(el("p", { class: "compare-foot" },
    `확인됨으로 바뀐 조건 ${fixed}개 · 교정에 쓴 공고 재실행 결과 (새 공고 성능과 별도 집계)`));
}

function describe(c) {
  const v = fmtValue(c);
  if (c.type !== "age") return v;
  return c.base_date ? `${BASE_DATE_LABEL[c.base_date]} ${v}` : `${v} (기준일 없음)`;
}
function conditionName(t) { return { age: "나이", income: "소득", period: "기간", benefit: "지원 내용" }[t] || t; }

function renderReviews() {
  const box = $("#review-list");
  box.innerHTML = "";
  const mine = state.reviews.filter((r) => r.notice_version_id === state.current.notice_version_id);
  $("#review-count").textContent = mine.length;
  if (!mine.length) {
    box.append(el("div", { class: "card compare-empty" }, "검토 기록 없음"));
    return;
  }
  for (const r of [...mine].reverse()) {
    const cond = findCondition(r.condition_id);
    box.append(el("div", { class: `card review-item s-${r.status}` }, [
      el("h4", {}, `${cond?.label || r.condition_id}: ${r.verdict === "correct" ? "맞음" : ERROR_LABEL[r.error_type]}`),
      el("p", {}, `${r.reason} (${fmtTime(r.reviewed_at)}, ${STATUS_LABEL[r.status]})`),
      el("details", {}, [el("summary", {}, "전송 데이터"), el("pre", {}, JSON.stringify(r, null, 2))]),
    ]));
  }
}

function findCondition(id) {
  for (const key of ["before", "after"]) {
    const c = state.run?.[key]?.conditions.find((x) => x.condition_id === id);
    if (c) return c;
  }
  return null;
}

/* ------------------------------------------------------------------ */
/* 동작                                                                 */
/* ------------------------------------------------------------------ */

async function startReading() {
  const n = state.current;
  const button = $("#run-btn");
  button.disabled = true;
  button.textContent = "읽는 중…";

  const res = await api.startReading({ task_id: "notice_reading", notice_version_id: n.notice_version_id });
  // 예시 모드: 교정 후 결과가 있으면 그걸 보여 줌
  state.run = await api.getRun(n.notice_version_id);
  state.view = state.run?.after ? "after" : "before";
  button.disabled = false;
  button.textContent = "다시 읽기";
  toast(`읽기 완료 · ${res.run_id}`);
  renderNotice();
}

function openReview(c, run, num) {
  state.reviewTarget = { c, run };
  const form = $("#review-form");
  form.reset();
  form.correct_quote.value = c.evidence.quote;
  if (c.type === "age" && !c.base_date) form.error_type.value = "MISSING_BASE_DATE";
  $("#review-target").textContent = `${num}. ${c.label || c.type} — AI 결과: ${fmtValue(c)}`;
  $("#review-dialog").showModal();
}

async function submitReview(formData) {
  const { c, run } = state.reviewTarget;
  const unsure = formData.get("unsure") === "on";
  const review = {
    notice_version_id: state.current.notice_version_id,
    run_id: run.run_id,
    condition_id: c.condition_id,
    verdict: "wrong",
    error_type: formData.get("error_type"),
    original: { value: c.value, base_date: c.base_date, evidence: c.evidence },
    correct: {
      value: formData.get("correct_value") || null,
      evidence: { document_id: c.evidence.document_id, quote: formData.get("correct_quote") || null },
    },
    reason: formData.get("reason"),
    status: unsure ? "needs_review" : "rejected",
    reviewed_at: new Date().toISOString(),
  };
  const res = await api.submitReview(review);
  state.reviews = state.reviews.filter((r) => !(r.condition_id === c.condition_id && r.run_id === run.run_id));
  state.reviews.push({ ...review, review_id: res.review_id });
  toast("수정 저장됨");
  renderConditions();
  renderSource();
  renderReviews();
}

async function quickVerify(c, run) {
  const review = {
    notice_version_id: state.current.notice_version_id,
    run_id: run.run_id,
    condition_id: c.condition_id,
    verdict: "correct",
    error_type: null,
    reason: "원문과 일치",
    status: "verified",
    reviewed_at: new Date().toISOString(),
  };
  const res = await api.submitReview(review);
  state.reviews = state.reviews.filter((r) => !(r.condition_id === c.condition_id && r.run_id === run.run_id));
  state.reviews.push({ ...review, review_id: res.review_id });
  toast("확인 저장됨");
  renderConditions();
  renderSource();
  renderReviews();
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
function fmtDay(iso) {
  const d = new Date(iso);
  return `${d.getMonth() + 1}월 ${d.getDate()}일`;
}
function fmtTime(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  return `${d.getMonth() + 1}월 ${d.getDate()}일 ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
function won(n) { return n >= 10000 && n % 10000 === 0 ? `${n / 10000}만 원` : `${n.toLocaleString()}원`; }
function fmtValue(c) {
  const v = c.value;
  if (v == null) return "값 없음";
  switch (c.type) {
    case "age": return `만 ${v.min}~${v.max}세`;
    case "period": return `${fmtDay(v.start)} ~ ${fmtDay(v.end)}`;
    case "income": return [`청년가구 ${v.youth_household}`, `원가구 ${v.origin_household}`, v.exclude && `${v.exclude} 제외`].filter(Boolean).join(", ");
    case "benefit":
      if (v.monthly) return `월 ${won(v.monthly)}, 최장 ${v.months}개월`;
      return `본인 ${won(v.self)} + 시 ${won(v.city)}, ${v.years}년`;
    default: return JSON.stringify(v);
  }
}
let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 2200);
}

/* ------------------------------------------------------------------ */
/* 시작                                                                 */
/* ------------------------------------------------------------------ */

document.addEventListener("DOMContentLoaded", async () => {
  const mode = $("#data-mode");
  if (API_BASE) { mode.textContent = "실제 API"; mode.classList.add("live"); }

  document.querySelectorAll(".view-tab").forEach((t) => {
    t.onclick = () => {
      document.querySelectorAll(".view-tab").forEach((x) => x.classList.toggle("active", x === t));
      for (const name of ["conditions", "compare", "reviews"]) $(`#tab-${name}`).hidden = name !== t.dataset.tab;
    };
  });
  $("#run-btn").onclick = startReading;

  // 검색: 입력할 때마다 목록을 거르고, Enter를 누르면 첫 번째 결과를 연다
  $("#notice-search").addEventListener("input", (e) => { state.query = e.target.value; renderNoticeList(); });
  $("#search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const first = filteredNotices()[0];
    if (first) selectNotice(first.notice_version_id);
  });
  $("#review-dialog").addEventListener("close", (e) => {
    if (e.target.returnValue === "submit") submitReview(new FormData($("#review-form")));
  });

  state.notices = await api.listNotices();
  renderNoticeList();
  if (state.notices.length) selectNotice(state.notices[0].notice_version_id);
});
