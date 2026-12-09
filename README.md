# MORPH

공공 지원사업 공고를 수집하고, 읽기 오류의 원인과 검증된 해결 방법을 기억해 다음 분석에 활용하는 적응형 AI 프로젝트입니다. 첫 데이터 범위는 서울 청년 지원사업입니다.

## 현재 개발 방향

1. 공고 본문과 첨부파일을 수집하고 원문과 버전을 저장합니다.
2. AI가 자격·기준일·신청기간·지원 내용 등을 근거와 함께 읽어냅니다.
3. 누락·숫자·단위·근거 오류를 점검하고, 해석이 모호한 사례는 사람이 원문을 확인합니다.
4. 검증된 해결 방법을 오류 유형·문서 형식·사이트별 적용 범위와 함께 저장합니다.
5. 다음 분석에서 맞는 기억을 찾아 활용하고, 처음 보는 공고로 개선 효과를 측정합니다.

읽기 오류 개선을 먼저 완성합니다. 새 사이트 적응과 기존 사이트 복구는 같은 개선 흐름으로 연결할 확장 항목입니다. 공고 변경에 따른 자격·계획 재계산은 추가 기능입니다.

## 역할 회의에서 볼 문서

- [5명 역할과 각자의 첫 작업](capstone-macro-defender-prep-morph-kickoff/docs/kickoff.md)
- [프로젝트 설명과 파일별 역할](capstone-macro-defender-prep-morph-kickoff/README.md)
- [모듈이 주고받을 데이터 예시](capstone-macro-defender-prep-morph-kickoff/docs/handoff.md)
- [공통 이름과 연결 규칙 초안](capstone-macro-defender-prep-morph-kickoff/docs/interface_rules.md)

회의에서는 담당자와 각자의 첫 결과 공유일을 정합니다. 각자 개발하면서 공통 입력·출력 형식을 맞춥니다. 소통은 디스코드, 작업과 변경 기록은 GitHub Issue와 PR에 남깁니다.

## 현재 준비 상태

저장소에는 개발 방향, 역할별 첫 작업, 연결 예시와 파일별 설명이 정리되어 있습니다. 실행 코드의 빈 파일은 담당자가 구현할 자리입니다. 기술 스택과 세부 인터페이스는 역할 회의 후 팀이 확정합니다.

## 로컬 DB 실행 (Windows PowerShell)

Docker Desktop을 열고 Linux 엔진이 시작될 때까지 기다립니다. 파일 탐색기에서 `compose.yaml`이 있는 `MORPH` 폴더를 열고, 주소 표시줄에 `powershell`을 입력해 Enter를 누릅니다. 아래 명령을 한 줄씩 실행합니다. 첫 명령에서 `compose.yaml`이 보여야 합니다.

```powershell
Get-Item -LiteralPath .\compose.yaml
docker compose up -d
docker compose wait flyway
docker compose ps -a
```

`up -d`는 DB를 백그라운드에서 시작하고, `wait flyway`는 V1~V5 적용이 끝날 때까지 기다립니다. `ps -a`의 `STATUS` 열에 `db`는 `Up … (healthy)`, `flyway`는 `Exited (0) …`로 표시되면 성공입니다. 명령이 실패하면 아래 **포트 충돌과 로그**를 확인합니다.

기본 접속 주소는 `127.0.0.1:5433`입니다. DB와 사용자 이름은 `morph`, 로컬 개발용 암호는 `morph-local-dev`입니다.

### 사용 후 정지

실행한 PowerShell 창에서 `docker compose down`을 실행합니다. 컨테이너가 내려가고 DB 데이터는 볼륨에 남습니다. `docker compose down -v`는 현재 프로젝트의 볼륨과 DB 데이터를 삭제하므로, 데이터 초기화가 필요할 때만 실행합니다.

### 새 로컬 DB에서 적용 및 재기동 확인

일반 실행을 마쳤다면 먼저 위 방법으로 정지해 5433 포트를 비웁니다. 별도 PowerShell 창을 같은 `MORPH` 폴더에서 열고, `$env:COMPOSE_PROJECT_NAME = 'morph-v5-smoke-01'`처럼 아직 쓰지 않은 이름을 설정합니다. 이 창에서 위 시작 명령을 실행하고 검증이 끝날 때까지 같은 창을 사용합니다.

DB와 Flyway 상태를 확인한 뒤 `docker compose exec db psql -X -v ON_ERROR_STOP=1 -U morph -d morph`로 접속합니다. 이력은 버전 `1`~`5`가 각각 한 행씩 `success = t`로 나와야 하고, `pg_trgm`은 한 행이 나와야 합니다. 재기동과 비교할 수 있도록 체크섬 5개를 확인합니다.

```sql
SELECT version, checksum, success FROM flyway_schema_history ORDER BY installed_rank;
SELECT extname, extversion FROM pg_extension WHERE extname = 'pg_trgm';
```

합성 후보는 새 로컬 DB에 한 번만 삽입합니다.

```sql
INSERT INTO correction_memories (memory_key, version, status, error_type, field, instruction)
VALUES ('compose-smoke-deadline', 1, 'candidate', 'DEADLINE_TIME_MISMATCH',
        'application_deadline', '마감 날짜만 명시되면 임의의 시각을 붙이지 않는다.');
```

```sql
SELECT id, status, instruction FROM correction_memories
WHERE memory_key = 'compose-smoke-deadline' AND version = 1;
```

후보가 `candidate` 상태로 한 행 조회되면 `id`를 확인합니다. `\q`를 입력해 PowerShell로 돌아온 뒤 같은 볼륨으로 다시 실행합니다.

```powershell
docker compose down
docker compose up -d
docker compose wait flyway
docker compose logs flyway
```

로그에 `Current version of schema "public": 5`와 `No migration necessary.`가 있는지 확인합니다. `docker compose exec db psql -X -v ON_ERROR_STOP=1 -U morph -d morph`로 다시 접속해 `SELECT`만 실행합니다. 이력 5행의 체크섬, `pg_trgm` 한 행, 후보 한 행의 `id`가 이전과 같으면 성공입니다.

`\q`로 나온 뒤 `docker compose down`으로 검증 환경을 정지합니다. 임시 검증 데이터까지 지워도 되는 경우에만 같은 창에서 `down` 대신 `docker compose down -v`를 실행합니다. 정리를 마치면 `Remove-Item Env:COMPOSE_PROJECT_NAME`으로 임시 프로젝트 설정을 해제하거나 검증 창을 닫습니다.

### 포트 충돌과 로그

- `docker ps --format 'table {{.Names}}\t{{.Ports}}'`로 `:5433->` 매핑을 확인합니다. Windows 앱의 점유는 `Get-NetTCPConnection -LocalPort 5433 -State Listen -ErrorAction SilentlyContinue`로 확인합니다. 충돌 시 `$env:MORPH_DB_PORT = '5434'`를 설정한 PowerShell 창에서 실행하면, Windows 앱이나 DB 도구의 접속 주소는 `127.0.0.1:5434`가 됩니다. 이 설정은 현재 PowerShell 창에 적용됩니다.
- 마이그레이션 오류는 `docker compose logs flyway`에서 확인합니다. DB 연결이나 준비 상태 오류는 `docker compose logs db`도 확인합니다.
