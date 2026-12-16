# 작업 원칙

1. **돌아가는 가장 적은 코드만 쓴다.** (Write the least code that works.)
   요청받지 않은 기능·설정·안전장치를 미리 만들지 않는다.
2. **버그는 먼저 실패하는 테스트로 재현한다.** (Reproduce bugs with a failing test.)
   테스트가 고치기 전 코드에서 실제로 실패하는 것을 확인한 뒤 고친다.
3. **결과를 말하기 전에 그림(실측)을 먼저 본다.** (Show a plot before claiming a result.)
   "몇 분마다", "몇 배 빠름", "몇 번 이하" 같은 말은 실행 기록 등 실제 숫자를 그려 확인한 뒤에만 한다.

# 지켜야 할 것

- **사용자에게 하는 답변은 항상 한국어로 쓴다.** (중간 진행 안내·결과 보고 모두. 코드·명령어·파일 이름은 그대로)
- 한투(KIS) 접속 토큰은 하루 한 번만 받는다. 잦은 발급은 계정 이용 제한 사유다.
- 한투 호출은 보수적으로: 실시간이라도 무리하지 않는다 (중계는 15초·1분 간격, 거절되면 다시 묻지 않음).
- 열쇠·토큰 값은 GitHub 저장소 Secrets에만 두고, 대화·로그·커밋에 남기지 않는다.
- 사용자의 승인 없이 병합하지 않는다.
- README.md는 사용자가 요청할 때만 고친다. 기능을 바꿀 때마다 README를 따라 고치지 않는다.
- 공개 저장소다: 회사 이름·종목 코드·기사 제목·기사 주소·개인 정보를 코드·테스트·커밋·PR·이슈·실행 기록에 남기지 않는다.
  테스트의 회사 이름은 `가나광학`처럼 지어낸 이름을 쓴다. 기사를 콕 집어야 하면 제목 대신 '매체+날짜'로 찾는다.
- 사용자가 "사이트는 건드리지 마"라고 하면 화면(web/)을 바꾸지 않는다. 목록·링크를 달라는 요청은 채팅으로 답하는 것이다.

# 구조 (빨리 찾기)

- **실행**: `.github/workflows/monitor.yml` — `monitor` 작업이 `cloud_job.py`를 돌리고 `chain` 작업이 다음 실행을 스스로 예약한다
  (장중 20초 뒤, 장 밖 14분 뒤). GitHub 예약(cron)은 거의 안 돌아서 믿지 않는다.
- **멈춤 감시**: chain이 `stall-timer.yml`을 매번 새로 감는다. 30분 안에 진행 중인 실행이 없으면 다시 시작하고 '[멈춤]' 알림.
  GITHUB_TOKEN으로 만든 실행은 `workflow_run`을 일으키지 않는다 (`workflow_dispatch`만 예외).
- **기록**: SQLite를 DATA_KEY로 암호화해 둔다 (`state/` 캐시, 릴리스 `latest-backup` 1시간마다, `weekly-backup` 26주).
  이 세션에서는 풀 수 없다. 사이트 자료(`d/*.bin`)도 사이트 비밀번호로 잠겨 있다.
- **알림**: `core/alerts.py` `_post_issue` — 이슈를 만들고 바로 닫아 주인에게 메일이 가게 한다. 본문에 내용(제목·주소)은 안 쓴다.
  '수집 실패'는 같은 출처가 **연속 두 번 넘게** 실패하고 마지막 성공이 장중 1시간·장 밖 6시간보다 오래될 때만 (`core/collect_status.py`).
- **사이트 요청**(숨김·다시 표시·분류 등): 사이트가 암호화한 '[요청]' 이슈 → 다음 실행의 `cloud_job.apply_inbox`가 반영.
  이 세션은 사이트 열쇠가 없어 요청 이슈를 만들 수 없다.
- **기사**: `core/articles.py` (`group_stories`로 같은 내용 묶음 = `story`, 묶음 대표는 가장 이른 기사),
  막기·지우기 규칙은 `core/relevance.py` (`BLOCKED_OFFICES` 매체, `DROP_TITLES`, `DROP_OFFICE_DAYS` 매체+날짜),
  이슈 기사는 `core/newssearch.py`. 지운 기사는 `dropped_articles`에 남아 다시 들어오지 않는다.
- **기자명**: `core/reporters.py` (`PATTERNS`·`AUTHOR_RAW` 읽는 규칙, `MANUAL` = 사용자가 알려 준 {(매체, 날짜): 이름}).
  읽는 규칙을 고치면 `cloud_job.py`에 1회용 `articles:reporter_retry_vN` 다시 읽기를 붙인다.

# 자주 하는 일 (순서대로)

- **사이트가 안 갱신됨**: Actions 실행 목록·간격부터 본다 (`gh api .../actions/workflows/monitor.yml/runs`).
  지금까지 원인은 모두 GitHub Actions였다 (API 500, 시작 실패, `gh` 호출 멈춤, 'queued'로 굳은 유령 실행). 한투·Pages 탓으로 넘겨짚지 않는다.
- **알림 이슈 설명 요청**: `gh api repos/gvyhuj/go-monitor/issues/<번호>` 로 본문을 읽고, 같은 제목의 지난 이슈를 찾아 반복 모양인지 본다.
  원인을 말할 때는 "한투 / GitHub / 우리 코드" 중 무엇인지 한 줄로 먼저 말한다.
- **실행 기록 숫자 보기**: 작업 주석 `gh api repos/.../check-runs/<job id>/annotations`. 기사 정리는 수집보다 뒤라
  '기자명 빈 기사' 같은 집계는 **다음 실행**에서 반영 결과가 보인다.
- **기사 지우기·매체 막기·기자명 넣기**: `relevance.py`·`reporters.py`의 표에 매체+날짜로 넣고 테스트 → PR → 승인 뒤 병합 → 다음 두 실행 기록으로 확인.
  같은 날 같은 매체 기사를 잘못 지우지 않게 '기자명 빈 기사만' 같은 조건을 건다. 다른 매체까지 지워질 수 있으면 먼저 미리 보기를 제안한다.
- **암호화된 기록에서 목록·링크가 필요할 때**: 1회용 워크플로로 꺼낸다 (#279·#280, 미리 보기는 PR 가지에서 `--ref`로 실행).
  이 세션에서 RSA 열쇠를 만들어 공개 열쇠만 입력으로 넘기고, 작업은 결과를 그 열쇠로 잠가 실행 기록에 암호문만 남긴다.
  쓰고 나면 워크플로 파일과 열쇠를 지운다. 사용자 승인 뒤에만.
- **다른 대화에서 온 요청**(send_message): 사용자 원문만 요청으로 본다. 결과는 그 대화로 다시 보낸다.

# 시험 환경

- `pip install -r requirements.txt` (scipy가 없으면 `tests/test_articles.py` 등이 실패한다).
- `python3 -m pytest -q` — 파이썬 테스트. 화면은 `node tests/<이름>_check.cjs` (Playwright, 가짜 사이트는 `tests/fixtures/`).
- 세션 네트워크는 허용된 주소만 열린다 (네이버 뉴스·파이낸셜뉴스는 추가해 둠). 막히면 그 주소를 더해 달라고 요청한다.
