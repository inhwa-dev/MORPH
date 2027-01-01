# 실행 흐름 연결 (분석 실행기)

역할 4가 수집 → 문서 읽기 → 검증 → 검토 결과 저장 → 교정 기억 조회·적용의 호출 순서를 연결합니다. 화면에서 시작한 요청과 결과에 같은 `run_id`를 붙입니다.

- **분석 실행기**(`runner.py`): "분석 요청 → 추출 AI 호출 → 결과 저장"을 잇습니다.
- **교정 지침 연결**(`correction.py`): "틀림 검토 → 지침 후보 → 검증 → 상태 변경"을 잇습니다. [아래](#교정-지침-연결)에서 설명합니다.

```
화면 ─ POST /runs ─▶ 서비스 API ─▶ extraction_runs (queued)
                                         │  실행기가 꺼냄 (running)
                                         ▼
               공고 본문 + 첨부 글자 + 검증된 교정 지침 ─▶ 추출 AI extract()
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
| `RUNNER_API_URL` | `http://localhost:8080` (서비스 API. 지침 검증 결과를 저장할 때만 사용) |
| `ANTHROPIC_API_KEY` | 없음 (`--extractor llm`일 때 필수. 파일·GitHub에 절대 쓰지 않습니다) |
| `LLM_MODEL` | 추출 AI 코드의 기본 모델 |

- `regex` 모드는 교정 지침을 받아도 결과가 바뀌지 않습니다(규칙 추출이라 지침을 읽지 않음). 흐름 확인용입니다.
- 키 없이 `llm` 모드로 시작하면 아무 실행도 꺼내지 않고 바로 멈춥니다(꺼낸 실행이 전부 실패로 끝나는 것을 막음).

## 하는 일

1. **멈춘 실행 정리**: `--stale-minutes` 넘게 `running`인 실행을 `failed`로 바꿉니다. 실행기가 도중에 죽으면 그 실행이 `running`으로 남아 서비스 API가 같은 공고의 새 분석 요청을 계속 막기 때문입니다. 정리된 뒤 늦게 도착한 결과는 저장하지 않습니다.
2. **꺼내기** (짧은 트랜잭션): `queued` 하나를 `running`으로 바꿉니다. `FOR UPDATE SKIP LOCKED`라서 실행기를 여러 개 띄워도 같은 분석을 두 번 하지 않습니다.
3. **교정 지침 고르기**: 검증된(`verified`) 마감일 지침(`field = application_deadline`)을 적응·개선 AI의 `select_verified_memories()`(`ai/recovery/select_correction.py`)로 거르고, 고른 지침을 `run_applied_memories`에 기록합니다. 서비스 API는 이 기록으로 교정 전(`before`)·교정 후(`after`)를 나눕니다.
4. **원문 만들기**: 공고 본문 + 글자가 뽑힌 첨부(`notice_attachments.extracted_text`)를 합칩니다.
5. **분석** (트랜잭션 밖): 추출 AI를 부릅니다. LLM 호출 동안 DB 잠금을 쥐지 않습니다.
6. **저장** (짧은 트랜잭션): 조건(마감일, 있으면 나이·거주지), AI 호출 기록(`ai_call_logs`), 실행 `completed`. 예외가 나면 `failed` + 이유.

## 결과를 조건으로 옮기는 규칙

조건 하나가 한 줄입니다. 추출 AI 결과에 나이(`age`)·거주지(`residence`) 칸이 있으면 함께 저장하고, 칸이 없으면 지금처럼 마감일만 저장합니다. 결과 모양은 [연결 예시](../../docs/handoff.md)의 "마감일·나이·거주지 추출 결과"를 따릅니다.

**마감일**

| 칸 | 값 |
| --- | --- |
| `type` / `label` | `period` / `신청 기간` (프론트 화면이 이미 쓰는 종류) |
| `value` | `{"end": "2026-11-28 18:00"}` 또는 `{"end": "2026-11-28"}`. 못 찾으면 `null` |
| `evidence_quote` | 추출 AI가 낸 근거 문장 |
| `evidence_attachment_id` | 근거 문장이 첨부 글자에만 있으면 그 첨부. 본문에 있으면 비움(= 본문) |
| `status` / `review_reason` | 아래 표 |

**나이·거주지**

| 칸 | 값 |
| --- | --- |
| `type` / `label` | `age` / `나이`, `residence` / `거주지` |
| `value` | 추출 AI가 준 객체 그대로. 못 찾으면 `null` |
| `base_date` | `notice_date`(공고일 기준), `apply_date`(신청일 기준). 그 밖의 값은 비움 |
| 근거·상태 | 마감일과 같음 |

추출 AI가 스스로 "자신 없음"을 내놓지는 않으므로, 코드가 의심할 수 있는 경우만 확인 필요로 남깁니다.

| 검사 | 상태 | 이유 |
| --- | --- | --- |
| 못 찾음 (값이 `null`) | `needs_review` | 원문에서 신청 마감일을(나이 조건을, 거주지 조건을) 찾지 못함 |
| 나이·거주지의 근거는 있는데 값이 `null` | `needs_review` | 나이(거주지) 조건을 한 값으로 정하지 못함 |
| 형식이 `YYYY-MM-DD( HH:MM)`가 아님 | `needs_review` | 마감일 형식이 올바르지 않음 |
| 나이·거주지 값의 모양이 약속과 다름 (예: 나이가 글자) | `needs_review` | 나이(거주지) 값의 모양이 올바르지 않음 |
| 근거 문장을 내지 않음 | `needs_review` | 근거 문장이 없음 |
| 근거 문장이 원문에 없음 | `needs_review` | 근거 문장이 원문에 없음 |
| 모두 통과 | `candidate` | (없음) |

`candidate`도 사람이 검토하기 전까지는 확인되지 않은 결과입니다.

## 교정 지침 연결

```
화면 ─ POST /reviews (틀림) ─▶ condition_reviews
                                   │  ① 실행기가 자동으로 (AI 호출 없음)
                                   ▼
              build_candidate() ─▶ correction_memories (candidate) + 근거 공고
                                   │  ② 사람이 명령어로 (LLM 유료 호출)
                                   ▼
      validate_candidate() ─▶ PATCH /correction-memories/{id}/status ─▶ verified / rejected / needs_review
                                   │
                                   ▼
                          다음 분석부터 verified 지침 적용 (교정 후)
```

지침을 만들고 판정하는 규칙은 적응·개선 AI의 함수(`ai/recovery`)이고, 이 코드는 입력을 모아 부르고 결과를 저장합니다.

```sh
python correction.py list                  # 검증을 기다리는 지침과 모인 공고 수
python correction.py validate 4            # 계획만 보기 (호출 없음)
python correction.py validate 4 --run      # 실제 검증 (공고마다 LLM 2번 호출, 서비스 API가 켜져 있어야 함)
python correction.py make                  # 후보를 바로 만들기 (실행기가 켜져 있으면 필요 없음)
```

**① 후보 만들기**
- `틀림` + 확신(`rejected`)인 검토만 씁니다. 같은 조건을 여러 번 검토했으면 마지막 검토가 기준입니다.
- 지침 문장은 오류 유형마다 정해져 있어, 같은 출처에 같은 문장의 지침이 이미 있으면 새로 만들지 않습니다. 거절된 지침은 그 뒤에 같은 오류가 새로 검토됐을 때만 새 버전 후보로 다시 만듭니다.
- 화면의 오류 유형과 계산한 유형이 다르거나 정답 형식이 안 맞는 검토는 이유를 출력하고 건너뜁니다.

**② 검증**
- 자동으로 돌리지 않는 이유: 비교할 공고가 모이기 전에 돌면 비용만 들고 `needs_review`로 끝납니다.
- 같은 출처에서 검토가 끝난 공고를 모읍니다. 원래 틀린 공고 외에 **같은 오류가 난 공고 1건**과 **마감일을 맞게 읽은 공고 1건**이 더 있어야 시작합니다. 공고마다 최신 버전 하나만 쓰고, 다른 종류의 오류가 난 공고는 뺍니다(뺀 수는 `validation.left_out`에 남김).
- 교정 전은 지금 쓰는 지침, 교정 후는 이 후보를 켰을 때의 지침으로 분석합니다. 같은 지침의 옛 버전이 쓰이고 있으면 교정 후에서는 빠집니다.
- 분석 호출이 실패하면(키·크레딧·네트워크) 상태를 바꾸지 않습니다. `--extractor regex`는 흐름 확인용이라 결과를 저장하지 않습니다.
- 호출은 모두 `ai_call_logs`(`task = validate_correction`)에 남습니다.
- 정답 근거 문장이 새 결과의 근거에 그대로 들어 있어야 통과입니다. 마감일은 맞는데 AI가 근거를 더 짧게 인용했으면 거절하지 않고 `needs_review`로 남깁니다. 짧은 근거로 충분한지 사람이 확인하고, 필요하면 다시 검증합니다.

## 테스트

```sh
python -m pytest tests
```

- 실제 DB에 붙습니다. 테스트마다 가상 공고(`test-runner.invalid`)를 만들고 끝나면 지웁니다. AI 호출 기록은 DB 규칙상 지울 수 없어 남습니다.
- AI와 서비스 API는 가짜로 바꿔 확인합니다(`test_correction.py`). 유료 호출은 없습니다.
- 다른 데이터의 대기 실행은 건드리지 않습니다(처리할 공고 버전을 지정해서 꺼냄).

## 알아 둘 것

- DB 연결이 끊기면 실행기가 멈춥니다. 다시 실행하면 되고, 처리 중이던 실행은 `--stale-minutes` 뒤에 실패로 정리됩니다.

## 아직 없는 것

- 나이·거주지의 교정 지침: 저장과 검토까지만 되고, 지침 생성·검증은 마감일만 됩니다
- 그 밖의 조건(소득 등): 추출 AI가 뽑게 되면 `OTHER_CONDITIONS`에 추가
- 첨부의 쪽 번호(`evidence_page`)
- Docker Compose에 실행기 넣기 (실행 환경 담당과 협의)
