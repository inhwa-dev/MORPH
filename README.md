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

Docker Desktop에서 Linux 컨테이너 엔진을 켜고 `MORPH` Git 루트에서 `docker compose up`을 실행합니다. PostgreSQL 17이 준비되면 Flyway가 V1~V5를 적용합니다. 같은 창에서 검증을 이어가려면 아래처럼 백그라운드에서 실행합니다.

```powershell
docker compose up -d
docker compose wait flyway
docker compose ps -a
```

`db`가 `healthy`이고 `flyway`가 `Exited (0)`이면 성공입니다. 기본 접속 정보는 `127.0.0.1:5433`, DB와 사용자 `morph`, 로컬 개발용 암호 `morph-local-dev`입니다.

### 새 로컬 DB에서 적용 및 재기동 확인

별도 새 볼륨으로 검증하려면 시작 전에 `$env:COMPOSE_PROJECT_NAME = 'morph-v5-smoke-01'`처럼 아직 쓰지 않은 프로젝트 이름을 정하고, 재기동까지 같은 PowerShell 창을 사용합니다.

DB와 Flyway 상태를 확인한 뒤 `docker compose exec db psql -X -v ON_ERROR_STOP=1 -U morph -d morph`로 접속합니다. 성공한 버전 `1`~`5`가 각각 한 번씩 나오고 `pg_trgm`이 조회되어야 합니다.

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

`\q`로 나온 뒤 `docker compose down`과 `docker compose up -d`를 순서대로 실행하고 `docker compose wait flyway`로 기다립니다. `down -v`는 볼륨을 삭제합니다. `docker compose logs flyway`에서 새 마이그레이션이 없음을 확인한 뒤, `SELECT`만 다시 실행해 체크섬 5건과 후보 ID 1건이 동일한지 확인합니다.

### 포트 충돌과 로그

- `docker ps --format 'table {{.Names}}\t{{.Ports}}'`로 `:5433->` 매핑을 확인합니다. Windows 앱의 점유는 `Get-NetTCPConnection -LocalPort 5433 -State Listen -ErrorAction SilentlyContinue`로 확인합니다. 충돌 시 실행 전에 `$env:MORPH_DB_PORT = '5434'`를 설정합니다.
- 마이그레이션 오류는 `docker compose logs flyway`에서 확인합니다. DB 연결이나 준비 상태 오류는 `docker compose logs db`도 확인합니다.
