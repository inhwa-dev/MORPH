# 실행 흐름 연결 (분석 실행기)

역할 4가 수집 → 문서 읽기 → 검증 → 검토 결과 저장 → 교정 기억 조회·적용의 호출 순서를 연결합니다. 화면에서 시작한 요청과 결과에 같은 `run_id`를 붙입니다.

이 폴더의 **분석 실행기**(`runner.py`)는 그중 "분석 요청 → 추출 AI 호출 → 결과 저장"을 잇습니다.

```
화면 ─ POST /runs ─▶ 서비스 API ─▶ extraction_runs (queued)
                                         │  실행기가 꺼냄 (running)
                                         ▼
               공고 제목 + 본문 + 첨부 글자 + 검증된 교정 지침 ─▶ 추출 AI extract()
                                         │
                                         ▼
         extraction_conditions 저장, ai_call_logs 기록, 실행 completed (실패하면 failed + 이유)
화면 ◀─ GET /notices/{id}/runs/latest ─ 서비스 API
```

## 실행

DB가 켜져 있어야 합니다(Flyway V1~V5 적용). 이 폴더에서:

```sh
# 처음 한 번
python3 -m venv .venv              # Windows: py -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 키 없이 흐름 확인 (규칙 추출, AI 호출 없음)
python runner.py --once --extractor regex

# 실제 추출 AI 사용
export ANTHROPIC_API_KEY=...       # Windows PowerShell: $env:ANTHROPIC_API_KEY = "..."
python runner.py                   # 계속 돌면서 대기 중인 분석을 처리 (멈출 때 Ctrl+C)
```

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `--extractor` | `llm` | `llm`: 추출 AI(`ai/extraction/deadline/extract_notice.py`), API 키 필요 / `regex`: 규칙 추출(`baseline_regex.py`), 키 불필요·테스트용 |
| `--once` | 꺼짐 | 대기 중인 분석을 모두 처리하고 끝냄 |
| `--interval` | `5` | 대기 중인 분석이 없을 때 다시 확인하는 간격(초) |
| `--stale-minutes` | `10` | 이 시간 넘게 `running`인 실행을 실패로 정리 |

| 환경변수 | 기본값 |
| --- | --- |
| `RUNNER_DB_URL` | `postgresql://morph:morph-local-dev@localhost:5433/morph` |
| `ANTHROPIC_API_KEY` | 없음 (`--extractor llm`일 때 필수. 파일·GitHub에 절대 쓰지 않습니다) |
| `LLM_MODEL` | 추출 AI 코드의 기본 모델 |

- `regex` 모드는 교정 지침을 받아도 결과가 바뀌지 않습니다(규칙 추출이라 지침을 읽지 않음). 흐름 확인용입니다.
- 키 없이 `llm` 모드로 시작하면 아무 실행도 꺼내지 않고 바로 멈춥니다(꺼낸 실행이 전부 실패로 끝나는 것을 막음).

## 하는 일

1. **멈춘 실행 정리**: `--stale-minutes` 넘게 `running`인 실행을 `failed`로 바꿉니다. 실행기가 도중에 죽으면 그 실행이 `running`으로 남아 서비스 API가 같은 공고의 새 분석 요청을 계속 막기 때문입니다. 정리된 뒤 늦게 도착한 결과는 저장하지 않습니다.
2. **꺼내기** (짧은 트랜잭션): `queued` 하나를 `running`으로 바꿉니다. `FOR UPDATE SKIP LOCKED`라서 실행기를 여러 개 띄워도 같은 분석을 두 번 하지 않습니다.
3. **교정 지침 고르기**: 검증된(`verified`) 마감일 지침(`field = application_deadline`)을 적응·개선 AI의 `select_verified_memories()`(`ai/recovery/select_correction.py`)로 거르고, 고른 지침을 `run_applied_memories`에 기록합니다. 서비스 API는 이 기록으로 교정 전(`before`)·교정 후(`after`)를 나눕니다.
4. **원문 만들기**: 공고 제목 + 본문 + 글자가 뽑힌 첨부(`notice_attachments.extracted_text`)를 합칩니다. 마감일이 제목에만 있는 공고("… 참가자 모집(~11/12)")가 있어 제목도 넣습니다.
5. **분석** (트랜잭션 밖): 추출 AI를 부릅니다. LLM 호출 동안 DB 잠금을 쥐지 않습니다.
6. **저장** (짧은 트랜잭션): 조건 한 줄, AI 호출 기록(`ai_call_logs`), 실행 `completed`. 예외가 나면 `failed` + 이유.

## 결과를 조건으로 옮기는 규칙

추출 AI는 지금 신청 마감일 하나만 뽑습니다.

| 칸 | 값 |
| --- | --- |
| `type` / `label` | `period` / `신청 기간` (프론트 화면이 이미 쓰는 종류) |
| `value` | `{"end": "2026-11-28 18:00"}` 또는 `{"end": "2026-11-28"}`. 못 찾으면 `null` |
| `evidence_quote` | 추출 AI가 낸 근거 문장 |
| `evidence_attachment_id` | 근거 문장이 첨부 글자에만 있으면 그 첨부. 본문에 있으면 비움(= 본문). 제목에만 있을 때도 비움 |
| `status` / `review_reason` | 아래 표 |

추출 AI가 스스로 "자신 없음"을 내놓지는 않으므로, 코드가 의심할 수 있는 경우만 확인 필요로 남깁니다.

| 검사 | 상태 | 이유 |
| --- | --- | --- |
| 마감일을 못 찾음 | `needs_review` | 원문에서 신청 마감일을 찾지 못함 |
| 형식이 `YYYY-MM-DD( HH:MM)`가 아님 | `needs_review` | 마감일 형식이 올바르지 않음 |
| 근거 문장을 내지 않음 | `needs_review` | 근거 문장이 없음 |
| 근거 문장이 원문에 없음 | `needs_review` | 근거 문장이 원문에 없음 |
| 모두 통과 | `candidate` | (없음) |

`candidate`도 사람이 검토하기 전까지는 확인되지 않은 결과입니다.

## 테스트

```sh
python -m pytest tests
```

- 실제 DB에 붙습니다. 테스트마다 가상 공고(`test-runner.invalid`)를 만들고 끝나면 지웁니다. AI 호출 기록은 DB 규칙상 지울 수 없어 남습니다.
- 다른 데이터의 대기 실행은 건드리지 않습니다(처리할 공고 버전을 지정해서 꺼냄).

## 알아 둘 것

- DB 연결이 끊기면 실행기가 멈춥니다. 다시 실행하면 되고, 처리 중이던 실행은 `--stale-minutes` 뒤에 실패로 정리됩니다.

## 아직 없는 것

- 마감일 외 조건(나이·소득 등): 추출 AI가 뽑게 되면 같은 방식으로 추가
- 첨부의 쪽 번호(`evidence_page`)
- Docker Compose에 실행기 넣기 (실행 환경 담당과 협의)
