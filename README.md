# MORPH

MORPH는 공공 지원사업 공고의 본문과 첨부파일을 수집하고, 공고를 읽는 과정에서 발견한 오류와 검증된 교정 지침을 다음 분석에 활용하는 프로젝트입니다. 첫 데이터 범위는 서울 청년 지원사업입니다.

## 로컬 DB 실행

이 안내는 **Windows와 macOS**에서 로컬 DB를 처음 실행하는 팀원을 위한 문서입니다. Docker Compose를 실행하면 PostgreSQL 17이 시작되고, DB가 준비되면 Flyway가 폴더에 있는 미적용 SQL 파일을 버전 순서대로 실행합니다. 현재 파일은 V1~V5이며, V6 이상이 추가되면 다음 실행의 적용 대상이 됩니다. 팀원마다 자신의 PC에 별도 테스트 DB가 생깁니다. Spring Boot API와 화면 실행은 후속 작업입니다.

### 1. Docker Desktop 설치

#### Windows

1. [Docker Desktop Windows 설치 안내](https://docs.docker.com/desktop/setup/install/windows-install/)에서 PC에 맞는 설치 파일을 내려받습니다. Windows의 **설정 → 시스템 → 정보 → 시스템 종류**에서 x64 또는 ARM64를 확인할 수 있습니다.
2. 설치 프로그램에서 WSL 2 사용 옵션이 표시되면 선택합니다. WSL 2는 Windows에서 Linux 컨테이너를 실행하는 데 사용됩니다. WSL 설치를 요청받으면 [Microsoft WSL 설치 안내](https://learn.microsoft.com/windows/wsl/install)를 따라 설치하고, 재시작 안내가 나오면 재시작합니다.
3. 시작 메뉴에서 Docker Desktop을 열고 엔진이 실행될 때까지 기다립니다. PowerShell을 열어 아래 명령을 한 줄씩 실행합니다. 첫 명령에서 서버 정보가 나오고, 두 번째 명령에서 Compose 버전이 나오면 준비된 상태입니다.

```powershell
docker version
docker compose version
```

#### macOS

1. 화면 왼쪽 위 **Apple 메뉴 → 이 Mac에 관하여**를 엽니다. **칩**에 Apple M 시리즈가 표시되면 Apple Silicon용, **프로세서**가 Intel이면 Intel용을 선택합니다. [Docker Desktop macOS 설치 안내](https://docs.docker.com/desktop/setup/install/mac-install/)
2. 내려받은 `Docker.dmg`를 열고 Docker 아이콘을 **응용 프로그램** 폴더로 끌어다 놓습니다. 응용 프로그램에서 Docker를 열어 초기 설정을 마치고 엔진이 시작될 때까지 기다립니다.
3. **터미널**을 열어 아래 두 명령으로 Docker 서버와 Compose 버전을 확인합니다.

```sh
docker version
docker compose version
```

#### Apple Silicon에서 Flyway 실행

Apple Silicon Mac에서도 2단계부터 그대로 진행합니다. Compose가 Flyway에만 Intel용 이미지(`linux/amd64`)를 지정합니다. PostgreSQL은 Docker 엔진에 맞는 Apple Silicon용 이미지(`linux/arm64`)를 사용합니다.

이전 안내를 따라 `DOCKER_DEFAULT_PLATFORM`을 설정한 터미널이라면 `unset DOCKER_DEFAULT_PLATFORM`으로 해제합니다. Intel용 PostgreSQL 이미지가 계속 선택되면 `docker pull --platform linux/arm64 postgres:17.12-bookworm`으로 Apple Silicon용 이미지를 받습니다. 그런 다음 2단계에서 연 `compose.yaml`이 있는 폴더에서 `docker compose down`으로 기존 컨테이너를 내리고, 3단계의 명령으로 시작합니다. DB 데이터는 볼륨에 남습니다.

##### PostgreSQL이 Apple Silicon용으로 실행되는지 확인

3단계에서 `db`가 `healthy`로 표시되면, `compose.yaml`이 있는 폴더의 같은 터미널에서 아래 두 명령을 실행합니다.

```sh
docker image inspect --format '{{.Os}}/{{.Architecture}}' "$(docker compose images -q db)"
docker compose exec -T db uname -m
```

첫 명령은 현재 DB 컨테이너가 사용하는 이미지의 CPU 방식을 보여줍니다. Apple Silicon에서는 `linux/arm64`가 정상입니다. 두 번째 명령은 실행 중인 DB 컨테이너에서 CPU 방식을 확인하며, 정상 결과는 `aarch64`입니다. `linux/amd64`나 `x86_64`가 보이면 PostgreSQL이 Intel용으로 실행 중이므로 위의 이미지 전환 절차를 확인합니다.

##### 기존 Intel용 DB가 시작되지 않을 때

기존 프로젝트를 실행했던 터미널에서 `docker compose logs db`로 오류를 확인한 뒤 `docker compose down`으로 컨테이너를 내립니다. 데이터가 든 기존 볼륨은 보존됩니다. `docker compose down -v`는 이 볼륨을 삭제하므로 기존 프로젝트에서는 사용하지 마세요.

같은 `compose.yaml` 폴더에서 **새 터미널**을 열고, 아직 쓰지 않은 프로젝트 이름과 비어 있는 포트를 지정합니다. 예시의 `55437`이 사용 중이면 다른 빈 포트로 바꿉니다.

```sh
unset DOCKER_DEFAULT_PLATFORM
export COMPOSE_PROJECT_NAME=morph-arm64-check-01
export MORPH_DB_PORT=55437
docker compose up -d
docker compose wait flyway
docker compose ps -a
```

새 프로젝트는 자체 빈 볼륨에 DB를 만듭니다. `db`가 `healthy`, `flyway`가 `Exited (0)`이면 위의 CPU 확인 명령도 실행합니다. 이 결과는 새 DB의 실행 확인이며, 기존 데이터 복구 여부는 별도로 확인해야 합니다. 검증을 마치면 **테스트 터미널에서** `docker compose down`을 실행하고 창을 닫습니다.

### 2. 프로젝트 폴더 준비

GitHub PR을 검토한다면 PR 상단에서 **변경을 올린 브랜치**의 전체 프로젝트를 받습니다. Git을 처음 사용한다면 해당 브랜치의 파일 목록에서 **Code → Download ZIP**을 눌러 압축을 풀어도 됩니다. 이미 Git으로 복제했다면 PR의 작업 브랜치로 전환합니다.

**Windows**에서는 파일 탐색기에서 `compose.yaml`이 있는 폴더를 열고, 주소 표시줄에 `powershell`을 입력한 뒤 Enter를 누릅니다. 아래 명령으로 Compose 파일과 V1~V5 SQL이 있는지 확인합니다. SQL 파일이 보이지 않으면 올바른 PR 브랜치를 받았는지 확인하세요.

```powershell
Get-Item -LiteralPath .\compose.yaml
Get-ChildItem -LiteralPath .\capstone-macro-defender-prep-morph-kickoff\backend\db\migration -Filter 'V*.sql' | Select-Object Name
```

**macOS**에서는 터미널을 열고 `cd`와 공백을 입력합니다. Finder에서 `compose.yaml`이 있는 폴더를 터미널 창으로 끌어다 놓고 Enter를 누릅니다. 아래 두 파일 경로가 표시되면 3단계로 넘어갑니다.

```sh
ls ./compose.yaml
ls ./capstone-macro-defender-prep-morph-kickoff/backend/db/migration/V*.sql
```

### 3. DB 시작 및 성공 확인

같은 PowerShell 또는 터미널 창에서 아래 명령을 한 줄씩 실행합니다. 처음 실행할 때는 PostgreSQL과 Flyway 이미지를 내려받습니다.

```powershell
docker compose up -d
docker compose wait flyway
docker compose ps -a
```

`ps -a`의 `STATUS`에서 **`db`는 `Up … (healthy)`**, **`flyway`는 `Exited (0)`**이면 성공입니다. Flyway는 SQL 적용을 마치면 종료하고 PostgreSQL은 계속 실행됩니다.

| DB 접속 항목 | 로컬 기본값 |
| --- | --- |
| 호스트 | `127.0.0.1` |
| 포트 | `5433` |
| 데이터베이스·사용자 | 둘 다 `morph` |
| 로컬 테스트용 기본 암호 | `morph-local-dev` |

DBeaver 같은 DB 도구에서 연결할 때 위 값을 사용합니다. 별도 프로그램 없이 확인하려면 PowerShell 또는 터미널에서 아래 명령을 실행합니다. `morph=#`가 표시되면 DB에 연결된 상태입니다. 이 화면에서 SQL을 입력하고, `\q`를 입력하면 PowerShell 또는 터미널로 돌아옵니다.

```powershell
docker compose exec db psql -X -v ON_ERROR_STOP=1 -U morph -d morph
```

### 4. 담당 역할별 첫 확인

| 역할 | 무엇을 확인하나요? | 어디서 시작하나요? |
| --- | --- | --- |
| 서비스 백엔드·DB | 마이그레이션과 제약조건이 의도대로 적용됐는지 확인합니다. | 아래 **V1~V5 적용 확인**을 실행합니다. API 연결은 실행 설정이 확정된 뒤 진행합니다. |
| 수집·인프라 | 공고·원문·첨부파일을 저장할 테이블과 DB 실행 환경을 확인합니다. | [V2 수집 테이블](capstone-macro-defender-prep-morph-kickoff/backend/db/migration/V2__collection_tables.sql)과 공통 규칙을 확인합니다. 수집 검증은 합의한 공고 한 건과 저장 방식으로 시작합니다. |
| 문서 읽기·조건 추출 | 추출 결과와 원문 근거가 어떤 데이터로 이어지는지 확인합니다. | [모듈별 데이터 예시](capstone-macro-defender-prep-morph-kickoff/docs/handoff.md)와 [V4 서비스 테이블](capstone-macro-defender-prep-morph-kickoff/backend/db/migration/V4__service_tables.sql)을 확인합니다. |
| 교정 지침·검증 | 교정 지침 후보를 저장하고 다시 읽을 수 있는지 확인합니다. | 아래 **교정 지침 후보 저장·조회**를 실행합니다. |
| 화면 | 화면에서 표시할 공고·조건·근거 필드를 확인합니다. | [모듈별 데이터 예시](capstone-macro-defender-prep-morph-kickoff/docs/handoff.md)를 사용해 화면 데이터를 준비합니다. API 연결은 응답 형식이 확정된 뒤 진행합니다. |

#### V1~V5 적용 확인

`morph=#` 화면에서 다음 SQL을 실행합니다. 현재 V1~V5 파일을 적용하면 버전 `1`~`5`가 각각 한 줄씩 나오고 `success`는 모두 `t`입니다. 이후 버전 파일이 있는 경우 그 버전도 결과에 표시됩니다. `pg_trgm`은 검색에 사용하는 PostgreSQL 확장이며, 두 번째 결과에 한 줄이 나와야 합니다.

```sql
SELECT version, checksum, success
FROM flyway_schema_history
ORDER BY installed_rank;

SELECT extname, extversion
FROM pg_extension
WHERE extname = 'pg_trgm';
```

#### 교정 지침 후보 저장·조회

같은 `morph=#` 화면에서 아래 SQL을 실행합니다. 예제는 로컬 테스트용 데이터입니다. 같은 예제를 다시 실행해도 이미 넣은 행은 유지됩니다. 조회 결과에 후보 한 건과 `candidate` 상태가 나오면 성공입니다.

```sql
INSERT INTO correction_memories (memory_key, version, status, error_type, field, instruction)
VALUES ('compose-smoke-deadline', 1, 'candidate', 'DEADLINE_TIME_MISMATCH',
        'application_deadline', '마감 날짜만 명시되면 임의의 시각을 붙이지 않는다.')
ON CONFLICT (memory_key, version) DO NOTHING;

SELECT id, status, instruction
FROM correction_memories
WHERE memory_key = 'compose-smoke-deadline' AND version = 1;
```

### 5. 사용 후 종료

DB 접속 화면에 있다면 `\q`로 PowerShell 또는 터미널로 돌아온 다음 아래 명령을 실행합니다. 다음에 같은 폴더에서 3단계 명령으로 다시 시작하면 저장한 데이터가 남아 있습니다.

```powershell
docker compose down
```

### 문제가 생겼을 때

| 상황 | 확인 방법 |
| --- | --- |
| Docker 서버에 연결할 수 없음 | Docker Desktop을 열고 엔진이 시작됐는지 `docker version`으로 확인합니다. |
| Compose 또는 SQL 폴더를 찾지 못함 | `compose.yaml`이 있는 폴더에서 실행했는지, [2단계](#2-프로젝트-폴더-준비)의 SQL 파일이 보이는지 확인합니다. |
| `5433` 포트를 다른 프로그램이 사용 중 | Windows는 `$env:MORPH_DB_PORT = '5434'`, macOS는 `export MORPH_DB_PORT=5434`를 같은 창에서 입력한 뒤 3단계를 다시 실행합니다. PC에서 DB에 접속할 때는 `127.0.0.1:5434`를 씁니다. |
| `flyway`가 `Exited (0)`이 아님 | `docker compose logs flyway`에서 실패한 SQL이나 연결 오류를 확인합니다. DB가 준비되지 않으면 `docker compose logs db`도 확인합니다. |
| 이전 버전으로 만든 테스트 DB에서 체크섬 오류가 남 | 이미 적용한 SQL 바이트가 현재 파일과 다른지 확인합니다. 아래의 새 프로젝트 검증 절차를 사용하면 기존 데이터를 보존한 채 새 DB에서 확인할 수 있습니다. |

<details>
<summary>인프라 검증 · 새 DB와 같은 데이터로 다시 실행하기</summary>

일반 로컬 DB를 `docker compose down`으로 종료해 기본 포트를 비웁니다. 같은 폴더에서 별도 PowerShell 또는 터미널 창을 엽니다. 아래 블록의 첫 줄은 Windows용입니다. macOS에서는 첫 줄 대신 `export COMPOSE_PROJECT_NAME=morph-v5-smoke-01`을 실행합니다. 두 운영체제 모두 아직 쓰지 않은 이름을 사용하세요.

```powershell
$env:COMPOSE_PROJECT_NAME = 'morph-v5-smoke-01'
docker compose up -d
docker compose wait flyway
docker compose ps -a
```

4단계에서 V1~V5 이력과 체크섬, `pg_trgm`, 후보의 ID를 확인합니다. `\q`로 나와 같은 PowerShell 또는 터미널 창에서 아래 명령을 실행합니다.

```powershell
docker compose down
docker compose up -d
docker compose wait flyway
docker compose logs flyway
```

SQL 파일을 추가하지 않고 다시 시작했다면 Flyway 로그에 이전과 같은 버전과 새로 적용할 항목이 없다는 메시지가 표시됩니다. DB에 다시 접속해 앞의 `SELECT`만 실행합니다. 적용 이력의 체크섬과 후보의 ID가 이전과 같으면 재기동 검증이 통과한 것입니다.

검증을 마치면 `docker compose down`으로 종료하고 창을 닫습니다. 해당 임시 프로젝트의 데이터까지 삭제해야 할 때만 프로젝트 이름을 확인한 뒤 `docker compose down -v`를 사용합니다. `-v`는 DB 데이터가 든 볼륨을 삭제합니다.

</details>

## 프로젝트 문서

- [프로젝트 구조와 파일별 역할](capstone-macro-defender-prep-morph-kickoff/README.md)
- [모듈별 데이터 예시](capstone-macro-defender-prep-morph-kickoff/docs/handoff.md)
- [공통 인터페이스 규칙](capstone-macro-defender-prep-morph-kickoff/docs/interface_rules.md)
