# MORPH

MORPH는 공공 지원사업 공고의 본문과 첨부파일을 수집하고, 공고를 읽는 과정에서 발견한 오류와 검증된 교정 지침을 다음 분석에 활용하는 프로젝트입니다. 첫 데이터 범위는 서울 청년 지원사업입니다.

## 로컬 DB·API 실행

이 안내는 **Windows와 macOS**에서 로컬 PostgreSQL DB와 Spring Boot 서비스 API를 처음 실행하는 팀원을 위한 문서입니다. Docker Compose를 실행하면 다음 순서로 자동 동작합니다.

1. `db`: PostgreSQL 17 데이터베이스가 시작되고 준비 상태(`healthy`)가 됩니다.
2. `flyway`: 미적용 SQL 파일(현재 V1~V5, 향후 V6 이상 포함)을 버전 순서대로 실행하고 성공(`Exited (0)`)으로 종료됩니다.
3. `api`: Flyway가 성공 종료된 뒤 Java 21 기반 Spring Boot 서비스 API가 시작되어 `http://127.0.0.1:8080`(`http://localhost:8080`)에서 요청을 받습니다.

팀원마다 자신의 PC에 별도 테스트 DB와 API가 실행됩니다. 화면(프론트엔드) 실행은 별도 안내를 따릅니다.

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

Apple Silicon Mac에서도 2단계부터 그대로 진행합니다. Compose가 Flyway에만 Intel용 이미지(`linux/amd64`)를 지정합니다. PostgreSQL과 API는 Docker 엔진에 맞는 Apple Silicon용 이미지(`linux/arm64`)를 사용합니다.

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

같은 `compose.yaml` 폴더에서 **새 터미널**을 열고, 아직 쓰지 않은 프로젝트 이름과 비어 있는 포트를 지정합니다. 예시의 `55437`·`18081`이 사용 중이면 다른 빈 포트로 바꿉니다.

```sh
unset DOCKER_DEFAULT_PLATFORM
export COMPOSE_PROJECT_NAME=morph-arm64-check-01
export MORPH_DB_PORT=55437
export MORPH_API_PORT=18081
docker compose up -d --build
docker compose ps -a
```

새 프로젝트는 자체 빈 볼륨에 DB를 만듭니다. `db`가 `healthy`, `flyway`가 `Exited (0)`, `api`가 `Up`이면 위의 CPU 확인 명령도 실행합니다. 이 결과는 새 DB의 실행 확인이며, 기존 데이터 복구 여부는 별도로 확인해야 합니다. 검증을 마치면 **테스트 터미널에서** `docker compose down`을 실행하고 창을 닫습니다.

### 2. 프로젝트 폴더 준비

GitHub PR을 검토한다면 PR 상단에서 **변경을 올린 브랜치**의 전체 프로젝트를 받습니다. Git을 처음 사용한다면 해당 브랜치의 파일 목록에서 **Code → Download ZIP**을 눌러 압축을 풀어도 됩니다. 이미 Git으로 복제했다면 해당 작업 브랜치로 전환합니다.

> **DB 볼륨 참고**: Docker Compose는 `<프로젝트 이름>_postgres-data` 이름으로 DB 데이터 볼륨을 만듭니다. `COMPOSE_PROJECT_NAME`을 따로 지정하지 않으면 현재 폴더 이름이 프로젝트 이름으로 쓰이므로, **작업 폴더 이름이나 `COMPOSE_PROJECT_NAME`이 달라지면 기존 DB가 아닌 별도 DB 볼륨을 사용**하게 됩니다.

**Windows**에서는 파일 탐색기에서 `compose.yaml`이 있는 폴더를 열고, 주소 표시줄에 `powershell`을 입력한 뒤 Enter를 누릅니다. 아래 명령으로 Compose 파일, V1~V5 SQL, API `Dockerfile`이 모두 있는지 확인합니다.

```powershell
Get-Item -LiteralPath .\compose.yaml
Get-ChildItem -LiteralPath .\capstone-macro-defender-prep-morph-kickoff\backend\db\migration -Filter 'V*.sql' | Select-Object Name
Get-Item -LiteralPath .\capstone-macro-defender-prep-morph-kickoff\backend\service-api\Dockerfile
```

**macOS**에서는 터미널을 열고 `cd`와 공백을 입력합니다. Finder에서 `compose.yaml`이 있는 폴더를 터미널 창으로 끌어다 놓고 Enter를 누릅니다. 아래 세 경로가 표시되면 3단계로 넘어갑니다.

```sh
ls ./compose.yaml
ls ./capstone-macro-defender-prep-morph-kickoff/backend/db/migration/V*.sql
ls ./capstone-macro-defender-prep-morph-kickoff/backend/service-api/Dockerfile
```

### 3. 실행 방법 선택 (Docker 전체 실행 vs 소스 코드 직접 실행)

작업 목적에 따라 **방법 A**와 **방법 B** 중 하나만 선택해 실행합니다. 두 방법 모두 기본으로 API `8080` 포트를 사용하므로 동시에 실행하면 포트 충돌이 납니다.

#### 방법 A. Docker로 DB·Flyway·API 한 번에 실행 (권장 · 팀원 공통)

프론트엔드·AI·수집 확인처럼 Java 코드를 직접 수정하지 않고 바로 API를 쓰고 싶을 때 사용합니다. Windows PowerShell과 macOS 터미널 모두 같은 명령을 실행합니다. 처음 실행할 때는 PostgreSQL·Flyway·Java 21 이미지를 내려받고 Gradle로 API 실행 파일(`bootJar`)을 빌드하므로 몇 분 걸릴 수 있습니다.

```sh
docker compose up -d --build
docker compose ps -a
docker compose logs --tail 30 api
```

다음 두 가지가 모두 보이면 성공입니다.

- `ps -a`의 `STATUS`에서 **`db`는 `Up … (healthy)`**, **`flyway`는 `Exited (0)`**, **`api`는 `Up …`**
- `api` 로그에 **`Started ServiceApiApplication`** 표시 (`up -d` 직후에는 Spring Boot 기동에 몇 초 걸릴 수 있으므로 아직 보이지 않으면 `docker compose logs --tail 30 api`를 한 번 더 실행하세요.)

API 코드 변경 없이 다시 켤 때는 `docker compose up -d`만 실행해도 됩니다.

#### 방법 B. 백엔드 소스 코드에서 직접 API 실행 (서비스 백엔드 개발용)

Java 코드를 수정하면서 빠르게 다시 실행(`bootRun`)해야 할 때는 **PostgreSQL과 Flyway만 Docker로 켜고**, API는 소스 폴더에서 직접 실행합니다. 이전에 방법 A로 Docker `api`를 켜 두었다면 먼저 `docker compose stop api`(또는 `docker compose down`)로 Docker API를 내려 `8080` 포트를 비웁니다.

1. `compose.yaml`이 있는 최상위 폴더에서 DB와 Flyway만 실행합니다. (Windows·macOS 공통)
   ```sh
   docker compose up -d db flyway
   docker compose wait flyway
   docker compose ps -a
   ```
   `db`가 `Up … (healthy)`, `flyway`가 `Exited (0)`이면 DB 준비가 끝난 것입니다.
2. 이어서 `service-api` 폴더에서 API를 직접 실행합니다. (PC에 Java 21이 설치되어 있어야 합니다.)
   - **Windows PowerShell**:
     ```powershell
     Set-Location -LiteralPath .\capstone-macro-defender-prep-morph-kickoff\backend\service-api
     .\gradlew.bat bootRun
     ```
   - **macOS 터미널**:
     ```sh
     cd ./capstone-macro-defender-prep-morph-kickoff/backend/service-api
     ./gradlew bootRun
     ```
   `Started ServiceApiApplication`이 표시되면 `http://127.0.0.1:8080`(`http://localhost:8080`)에서 동작합니다. 종료할 때는 실행 창에서 `Ctrl + C`를 누른 뒤, 최상위 폴더에서 `docker compose down`으로 DB를 내립니다.

#### 기본 접속 정보 및 환경변수

| 구분 | 항목 | 로컬 기본값 | 변경용 환경변수 |
| --- | --- | --- | --- |
| API | 주소·포트 | `http://127.0.0.1:8080` (`http://localhost:8080`) | `MORPH_API_PORT` |
| API | 허용 화면 주소(CORS) | `http://localhost:*,http://127.0.0.1:*` | `MORPH_CORS_ALLOWED_ORIGIN_PATTERNS` |
| DB | 호스트·포트 | `127.0.0.1:5433` | `MORPH_DB_PORT` |
| DB | 데이터베이스·사용자 | 둘 다 `morph` | `MORPH_DB_NAME`, `MORPH_DB_USER` |
| DB | 로컬 테스트용 기본 암호 | `morph-local-dev` | `MORPH_DB_PASSWORD` |

- Compose 내부에서 Docker `api` 컨테이너는 `DB_URL=jdbc:postgresql://db:5432/morph`로 PostgreSQL에 연결합니다. PC에서 DBeaver 같은 DB 도구로 접속하거나 방법 B(`bootRun`)로 연결할 때는 `127.0.0.1:5433`을 사용합니다.
- **기존 DB 볼륨과 환경변수 주의**: `MORPH_DB_NAME`, `MORPH_DB_USER`, `MORPH_DB_PASSWORD`는 **새 빈 DB 볼륨을 처음 만들 때만** PostgreSQL 초기화에 적용됩니다. 기존 DB 볼륨을 그대로 둔 채 이 환경변수만 바꿔도 이미 만들어진 DB 계정과 암호는 자동으로 바뀌지 않으므로 Flyway나 API 접속 오류가 날 수 있습니다. 계정·암호를 바꿔 시험하려면 새 프로젝트 이름(`COMPOSE_PROJECT_NAME`)으로 별도 볼륨을 만들어 사용하세요.

### 4. 기본 동작 확인 (읽기 전용 · 기존 데이터 보존)

일반 개발 환경에서는 기존 데이터를 덮어쓰거나 지우지 않도록 **조회 명령**으로 먼저 정상 동작을 확인합니다.

#### API 응답 확인 (`GET /notices`)

아래 명령은 `MORPH_API_PORT`가 설정되어 있으면 그 포트를, 없으면 기본 `8080` 포트를 사용합니다. 처음 만든 빈 DB라면 `[]`(빈 목록)가 나오는 것이 정상입니다. (브라우저에서는 `http://localhost:8080/notices`로도 확인할 수 있습니다.)

- **Windows PowerShell** (한글 UTF-8 디코딩 및 `localhost` IPv6 지연 방지용 `127.0.0.1` 사용):
  ```powershell
  $apiPort = if ($env:MORPH_API_PORT) { $env:MORPH_API_PORT } else { '8080' }
  $apiBase = "http://127.0.0.1:$apiPort"
  $noticesRes = Invoke-WebRequest -UseBasicParsing -Uri "$apiBase/notices"
  [System.Text.Encoding]::UTF8.GetString($noticesRes.RawContentStream.ToArray())
  ```
- **macOS 터미널**:
  ```sh
  API_BASE="http://127.0.0.1:${MORPH_API_PORT:-8080}"
  curl -sS "$API_BASE/notices"
  ```

#### DB 직접 확인 (`psql`)

별도 DB 프로그램 없이 마이그레이션 이력과 `pg_trgm` 확장을 확인하려면 아래 명령으로 `morph=#` 화면에 들어갑니다. (Windows·macOS 공통)

```sh
docker compose exec db psql -X -v ON_ERROR_STOP=1 -U morph -d morph
```

`morph=#` 화면에서 다음 SQL을 실행합니다. 버전 `1`~`5`의 `success`가 모두 `t`이고 `pg_trgm` 한 줄이 나오면 정상입니다. 확인 후 `\q`로 나옵니다.

```sql
SELECT version, checksum, success
FROM flyway_schema_history
ORDER BY installed_rank;

SELECT extname, extversion
FROM pg_extension
WHERE extname = 'pg_trgm';
```

> **가상 공고 적재 및 교정 지침 저장 테스트 주의**: `dev/sample_notices.sql`은 실행할 때 기존 데모 출처(`https://example.org/demo-board`)의 공고와 관련 데이터를 먼저 삭제하고 다시 넣습니다. 기존 개발 DB 데이터를 지키려면 일반 개발 환경에서 바로 실행하지 말고, 아래 **별도 검증용 Compose 프로젝트** 절차를 사용하세요.

### 5. 담당 역할별 첫 확인

| 역할 | 무엇을 확인하나요? | 어디서 시작하나요? |
| --- | --- | --- |
| 서비스 백엔드·DB | 마이그레이션과 API 엔티티 대조(`validate`), 공고·교정 지침 API 동작을 확인합니다. | [서비스 API 안내](capstone-macro-defender-prep-morph-kickoff/backend/service-api/README.md), 위 **방법 B(소스 직접 실행)** 및 아래 **별도 검증용 프로젝트** 절차를 사용합니다. |
| 수집·인프라 | 공고·원문·첨부파일을 저장할 테이블과 DB·API 실행 환경을 확인합니다. | [V2 수집 테이블](capstone-macro-defender-prep-morph-kickoff/backend/db/migration/V2__collection_tables.sql)과 공통 규칙을 확인합니다. 수집 검증은 합의한 공고 한 건과 저장 방식으로 시작합니다. |
| 문서 읽기·조건 추출 | 추출 결과와 원문 근거가 어떤 데이터로 이어지는지 확인합니다. | [모듈별 데이터 예시](capstone-macro-defender-prep-morph-kickoff/docs/handoff.md)와 [V4 서비스 테이블](capstone-macro-defender-prep-morph-kickoff/backend/db/migration/V4__service_tables.sql)을 확인합니다. |
| 교정 지침·검증 | 교정 지침 후보를 API로 저장하고 다시 읽을 수 있는지 확인합니다. | 아래 **별도 검증용 프로젝트**에서 교정 지침 저장·조회 명령을 실행합니다. |
| 화면 | `http://localhost:8080/notices` 응답이 화면 초안과 맞는지 확인합니다. | 방법 A로 실행한 뒤 화면을 `localhost` 주소(예: VS Code Live Server)로 열어 `http://localhost:8080` API에 연결합니다. |

### 6. 사용 후 종료

DB 접속 화면(`morph=#`)에 있다면 `\q`로 터미널로 돌아온 다음 아래 명령을 실행합니다. API·Flyway·DB 컨테이너가 모두 종료되고, 저장한 DB 데이터는 볼륨에 남습니다. (Windows·macOS 공통)

```sh
docker compose down
```

다음에 같은 폴더에서 `docker compose up -d`로 다시 실행하면 이전에 넣은 데이터가 그대로 유지됩니다. 테스트 DB 데이터를 완전히 지우고 빈 상태로 초기화해야 할 때만 `docker compose down -v`를 사용합니다. (`-v`는 현재 프로젝트의 DB 데이터 볼륨을 삭제합니다.)

### 문제가 생겼을 때

| 상황 | 확인 방법 |
| --- | --- |
| Docker 서버에 연결할 수 없음 | Docker Desktop을 열고 엔진이 시작됐는지 `docker version`으로 확인합니다. |
| Compose·SQL·Dockerfile 경로를 찾지 못함 | `compose.yaml`이 있는 폴더에서 실행했는지, [2단계](#2-프로젝트-폴더-준비)의 파일들이 보이는지 확인합니다. |
| `5433` 포트를 다른 프로그램이 사용 중 | Windows는 `$env:MORPH_DB_PORT = '5434'`, macOS는 `export MORPH_DB_PORT=5434`를 같은 창에서 입력한 뒤 다시 실행합니다. PC에서 DB에 접속할 때는 `127.0.0.1:5434`를 씁니다. |
| `8080` 포트를 다른 프로그램이 사용 중 | 방법 B(`bootRun`)를 쓸 때는 먼저 Docker `api`를 `docker compose stop api`로 끕니다. 다른 프로그램이 `8080`을 쓰고 있다면 Windows는 `$env:MORPH_API_PORT = '8081'`, macOS는 `export MORPH_API_PORT=8081`을 같은 창에서 입력한 뒤 다시 실행합니다. |
| `flyway`가 `Exited (0)`이 아니거나 `api`가 시작되지 않음 | `docker compose logs flyway`와 `docker compose logs db`를 먼저 확인합니다. Flyway가 성공해야 `api`가 시작됩니다. |
| DB 계정·암호 인증 오류가 남 | 기존 DB 볼륨에 `MORPH_DB_USER`·`MORPH_DB_PASSWORD`·`MORPH_DB_NAME`을 나중에 바꿔 실행하면 기존 볼륨의 계정 정보와 맞지 않아 실패합니다. 원래 값으로 되돌리거나 새 `COMPOSE_PROJECT_NAME`으로 별도 볼륨을 만드세요. |
| `api`가 시작 직후 종료됨 | `docker compose logs api`에서 DB 연결 오류나 `Schema-validation` 오류를 확인합니다. |
| 이전 버전으로 만든 테스트 DB에서 체크섬 오류가 남 | 이미 적용한 SQL 바이트가 현재 파일과 다른지 확인합니다. 아래의 별도 검증용 프로젝트 절차를 사용하면 기존 데이터를 보존한 채 새 DB에서 확인할 수 있습니다. |

<details>
<summary>별도 검증용 프로젝트 · 가상 공고 적재, 교정 지침 저장·조회 및 재기동 데이터 유지 확인</summary>

`dev/sample_notices.sql`은 기존 데모 공고(`https://example.org/demo-board`)와 관련 데이터를 먼저 삭제한 뒤 다시 넣습니다. 일반 개발 환경 데이터를 건드리지 않도록 반드시 **새 PowerShell 또는 터미널 창**을 열고, 아직 쓰지 않은 프로젝트 이름과 빈 포트를 지정해 별도 DB 볼륨과 별도 API 포트(`18080`)에서 검증하세요.

#### 1) 격리된 테스트 환경 실행

- **Windows PowerShell**:
  ```powershell
  $env:COMPOSE_PROJECT_NAME = 'morph-api-smoke-01'
  $env:MORPH_DB_PORT = '55438'
  $env:MORPH_API_PORT = '18080'
  $apiBase = "http://127.0.0.1:$env:MORPH_API_PORT"

  docker compose up -d --build
  docker compose ps -a
  docker compose logs --tail 30 api
  ```
- **macOS 터미널**:
  ```sh
  export COMPOSE_PROJECT_NAME=morph-api-smoke-01
  export MORPH_DB_PORT=55438
  export MORPH_API_PORT=18080
  API_BASE="http://127.0.0.1:$MORPH_API_PORT"

  docker compose up -d --build
  docker compose ps -a
  docker compose logs --tail 30 api
  ```

`db`가 `Up … (healthy)`, `flyway`가 `Exited (0)`, `api`가 `Up …`이고 `api` 로그에 `Started ServiceApiApplication`이 보이면 다음 단계로 진행합니다. (아래 모든 API 명령은 `$apiBase` / `$API_BASE`를 사용하므로 실행 중인 `8080` 개발 환경에 요청이 섞이지 않습니다.)

#### 2) 가상 공고 2건 적재 및 공고 목록·상세 조회

- **Windows PowerShell** (첫 줄은 PowerShell 5.1 파이프 한글 깨짐 방지용 UTF-8 설정):
  ```powershell
  $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
  Get-Content -Raw -Encoding UTF8 -LiteralPath .\capstone-macro-defender-prep-morph-kickoff\backend\service-api\dev\sample_notices.sql | docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U morph -d morph

  $noticesRes = Invoke-WebRequest -UseBasicParsing -Uri "$apiBase/notices"
  $notices = [System.Text.Encoding]::UTF8.GetString($noticesRes.RawContentStream.ToArray()) | ConvertFrom-Json
  $notices | Select-Object notice_id, version_no, title, agency

  $detailRes = Invoke-WebRequest -UseBasicParsing -Uri "$apiBase/notices/$($notices[0].notice_id)"
  [System.Text.Encoding]::UTF8.GetString($detailRes.RawContentStream.ToArray()) | ConvertFrom-Json | ConvertTo-Json -Depth 5
  ```
- **macOS 터미널**:
  ```sh
  docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U morph -d morph \
    < capstone-macro-defender-prep-morph-kickoff/backend/service-api/dev/sample_notices.sql

  curl -sS "$API_BASE/notices"
  curl -sS "$API_BASE/notices/2"
  ```

`COMMIT` 후 공고 2건이 보이고 첫 공고의 `version_no`가 `2`(최신 버전), 상세 조회에 `documents` 목록이 나오면 성공입니다.

#### 3) 교정 지침 저장 및 단건·조건 조회

- **Windows PowerShell**:
  ```powershell
  $payload = @'
  {
    "memory_key": "compose-api-smoke-deadline",
    "version": 1,
    "error_type": "DEADLINE_TIME_MISMATCH",
    "field": "application_deadline",
    "applies_when": "공고의 신청 마감 일시를 추출할 때",
    "instruction": "날짜만 명시되면 임의의 시각을 붙이지 않는다.",
    "scope": { "condition_types": ["period"] }
  }
  '@
  $postRes = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$apiBase/correction-memories" -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($payload))
  $created = [System.Text.Encoding]::UTF8.GetString($postRes.RawContentStream.ToArray()) | ConvertFrom-Json
  $created | ConvertTo-Json -Depth 5

  $byIdRes = Invoke-WebRequest -UseBasicParsing -Uri "$apiBase/correction-memories/$($created.id)"
  [System.Text.Encoding]::UTF8.GetString($byIdRes.RawContentStream.ToArray()) | ConvertFrom-Json | ConvertTo-Json -Depth 5

  $searchRes = Invoke-WebRequest -UseBasicParsing -Uri "$apiBase/correction-memories?memory_key=compose-api-smoke-deadline"
  [System.Text.Encoding]::UTF8.GetString($searchRes.RawContentStream.ToArray()) | ConvertFrom-Json | ConvertTo-Json -Depth 5
  ```
- **macOS 터미널**:
  ```sh
  curl -sS -X POST "$API_BASE/correction-memories" \
    -H 'Content-Type: application/json' \
    -d '{"memory_key":"compose-api-smoke-deadline","version":1,"error_type":"DEADLINE_TIME_MISMATCH","field":"application_deadline","applies_when":"공고의 신청 마감 일시를 추출할 때","instruction":"날짜만 명시되면 임의의 시각을 붙이지 않는다.","scope":{"condition_types":["period"]}}'

  curl -sS "$API_BASE/correction-memories/1"
  curl -sS "$API_BASE/correction-memories?memory_key=compose-api-smoke-deadline"
  ```

저장 응답에 `id`와 `status: "candidate"`가 나오고 단건 조회·조건 검색에서 같은 한글 지침이 보이면 성공입니다. 같은 `memory_key`와 `version`을 다시 보내면 중복 오류(HTTP 409)가 납니다.

#### 4) 재기동 후 데이터 유지 확인 및 종료

같은 창에서 재기동합니다. (Windows·macOS 공통)

```sh
docker compose down
docker compose up -d
docker compose ps -a
docker compose logs flyway
docker compose logs --tail 30 api
```

Flyway 로그에 `No migration necessary`가 나오고 `api`에 `Started ServiceApiApplication`이 보이면, 아래 조회 명령으로 공고 2건과 저장한 교정 지침이 그대로 남아 있는지 확인합니다.

- **Windows PowerShell**:
  ```powershell
  $noticesRes = Invoke-WebRequest -UseBasicParsing -Uri "$apiBase/notices"
  ([System.Text.Encoding]::UTF8.GetString($noticesRes.RawContentStream.ToArray()) | ConvertFrom-Json) | Select-Object notice_id, version_no, title

  $byIdRes = Invoke-WebRequest -UseBasicParsing -Uri "$apiBase/correction-memories/$($created.id)"
  [System.Text.Encoding]::UTF8.GetString($byIdRes.RawContentStream.ToArray()) | ConvertFrom-Json | ConvertTo-Json -Depth 5
  ```
- **macOS 터미널**:
  ```sh
  curl -sS "$API_BASE/notices"
  curl -sS "$API_BASE/correction-memories/1"
  ```

검증을 마치면 **테스트 창에서** `docker compose down`으로 종료하고 창을 닫습니다. 해당 임시 프로젝트의 데이터까지 삭제해야 할 때만 프로젝트 이름을 확인한 뒤 `docker compose down -v`를 사용합니다.

</details>

## 프로젝트 문서

- [서비스 API 안내](capstone-macro-defender-prep-morph-kickoff/backend/service-api/README.md)
- [프로젝트 구조와 파일별 역할](capstone-macro-defender-prep-morph-kickoff/README.md)
- [모듈별 데이터 예시](capstone-macro-defender-prep-morph-kickoff/docs/handoff.md)
- [공통 인터페이스 규칙](capstone-macro-defender-prep-morph-kickoff/docs/interface_rules.md)
