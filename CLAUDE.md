# 작심삼백일 (jaksim-bot)

취준 스터디용 디스코드 봇. 매일 직무별 미션(백준·SQL·면접 질문·지원 일정)을 보내고, 백준허브 커밋·solved.ac·AI 채점·노션·인증 사진으로 완료를 자동 판정한다.
서비스 이름은 "작심삼백일", 레포는 `jaksim-bot`. 기획서: https://claude.ai/artifact/N6s3H4zjkqwGfy1xZjE4GW

## 구조
- `core/` 채널과 무관한 로직 (미션, 판정, 면접 채점, 스터디·역할·한도 `tenancy.py`, 저장소 `repo.py`)
  - 직무 체계 `jobs.py`, 직무별 미션 팩 `packs.py`, 직무 면접 질문 생성 `jobq.py`
  - 인증 확인 규칙 `proof.py` + 사진 AI `vision.py`(큰 사진·HEIC는 봇이 긴 변 2048px JPEG로 줄여 보냄), 활동 점수·레벨 `levels.py`
  - 노션 지원 현황 `applications.py`, 채용 메일 분류 `mailparse.py`, solved.ac 확인 `verify.py`
  - 지원 현황 DB의 '지원일' 속성: 메일 연동이 처음 돌 때 봇이 DB에 추가하고(`applyDateProp`), 지원 완료 메일의 날짜를 넣는다. 1일1지원·주간 지원 수는 '지원일' > 메일로 확인한 날(봇 DB `APPLYDAY#<페이지 ID>`) > 페이지 만든 날 순서로 세고, 오늘 받은 지원 메일은 이미 있는 회사여도 오늘 1일1지원으로 체크한다 (backfill로 들어온 지난 메일은 기록만, 불합격·면접 메일로 처음 만든 행은 지원한 날을 모르므로 세지 않음). 사용자가 노션 열을 지울 수 있으므로 봇은 DB에 실제로 있는 열에만 쓰고, '제출 여부' 열이 없으면 적힌 곳을 모두 지원한 곳으로 본다
  - 개인 설정 `settings.py` (`/설정`): 알고리즘·SQL·면접 트랙별 개수, 기본 습관, 기상 시각, 혼자 하기. 우선순위는 스터디 종류 최소 기준 > 개인 설정 > 직무 팩 기본값
  - 기본 습관 4개(⏰ 기상 · 📮 1일1지원 · 🏃 운동 · 📰 기사 스크랩)는 미션 항목(`type: habit`)이라 `/인증` 사진 등으로만 완료되고, 00:05 자정 판정에서 다른 미션과 똑같이 미완료로 센다. 1일1지원 습관이 켜져 있으면 `/지원설정` 하루 목표 항목은 뺀다
  - 자격증 디데이 `certs.py` (`/자격증`): 종목·회차로 공식 일정 자동 입력(`core/certdata.py`, 해마다 갱신) → 접수·시험·발표 디데이를 아침 미션에 알리고, 시험 14일 전부터 자격증 공부 미션(`/인증 종류:자격증`)
  - 기사 스크랩 `scrap.py` (`/스크랩설정`): `/지원설정` 때 같은 노션 페이지에 '📰 기사 스크랩' DB를 봇이 만들고, `/스크랩설정`으로 다시 만들거나 기존 DB를 연결한다. 오늘(KST) 만든 페이지에 기사 링크(링크 속성·본문 링크·북마크) + 링크를 뺀 자기 글 50자 이상이 있으면 밤 리마인드·자정 판정·`/확인` 때 스크랩 습관을 자동 체크 (`verifier: notion_or_proof`, `/인증` 사진도 가능)
  - 면접 답변: 미션 메시지의 면접 [답변하기] 버튼(`custom_id` = `iv:<주인 디스코드 ID>:<YYYYMMDD>:<미션 위치>`, 본인·오늘 미션만)은 봇이 만든 웹후크·DM 메시지에만 붙는다 (웹후크 전송은 `with_components=true`). 답변 입력 창은 Text Display로 질문 전체를 보여 준다. 약점 반복: 70점 미만 질문은 `WEAK#` 항목으로 저장해 3일 뒤부터 하루 1개씩 다시 낸다
  - 미션 메시지 모양(`channels/discord.py` `mission_message`): Components V2(`flags` 1<<15, `content` 없음). 🌱 공통 미션(습관·자격증·지원)과 💼 직무 미션(문제·면접) 상자로 나누고, 줄마다 [인증](`pf:<주인 디스코드 ID>:<YYYYMMDD>:<종류>` → 사진 올리기 입력 창 `proof:<종류>`)·[답변] 버튼을 붙인다. 부품 40개 한도를 넘으면 직무 상자부터 버튼을 아래로 모은다. 기본 웹훅에는 `message_text`로 글만 보낸다
  - 공부하러 가기 `study.py`: CS 질문이 있는 미션 메시지의 버튼(`st:<주인 디스코드 ID>:<YYYYMMDD>`, 본인만). CS 기본은 `data/study_links.json`(`python3 -m eval.rag.study_links` 로 만듦, 링크만)의 글, CS 심화는 노션 페이지, 둘 다 구글 검색 링크. AI 호출·DB 색인 조회 없음
  - CS 공부 자료 `library.py`: 개발 라운지에 CS 기본 분야별 글 9개(질문 + 링크만, 채점 핵심은 싣지 않음). 스케줄러 Lambda를 `{"job":"library"}` 로 수동 실행하면 올리고, 다시 실행하면 바뀐 글만 고친다. 글·메시지 ID는 `GUILD#<id>`/`LIBRARY`. 라운지에 `공부자료` 태그가 없으면 만들어 붙이고, 멤버도 이 태그로 직접 공유한다. 질문 은행이나 `study_links.json`을 바꾸면 배포 뒤 다시 실행한다. [공부하러 가기]는 개발 직군에게 이 글의 해당 메시지 링크를, 다른 직군과 CS 심화는 기존 링크를 보여 준다
  - 해설 보기 `explain.py`: 통과 못 한 CS 기본 질문의 채점 결과에 핵심 선택 메뉴(`ex:<주인 디스코드 ID>:<질문 id>`)를 붙이고, DynamoDB 색인(`EXPLAIN#<버전>#<질문 id>`, `scripts/load_explain_index.py` 로만 넣음)의 근거로 해설한다. 근거가 부족하거나 인용이 본문에 없으면 만들지 않고, 출처 링크와 MIT 고지를 항상 붙인다. 하루 5회(`explainCalls`, 채점과 별도), 실패하면 환불
  - 기술블로그 피드 `feed.py`: 매일 07:40(`aws_scheduler_schedule.feed`, `{"job":"feed"}`) 개발 라운지 포럼에 토스·카카오·당근·무신사·여기어때·요기요 RSS의 최근 3일 새 글(영어판 제외)을 허브마다 하루 최대 3개, AI 세 줄 요약 + 면접 질문과 함께 올린다(원문은 옮기지 않음). 글 정보는 `FEED#<id>` 에 저장하고, [내 스크랩에 담기] 버튼(`feed:scrap:<id>`)은 내 노션 기사 스크랩 DB에 제목·링크 페이지를 만든다
  - 기사 `news.py`: 같은 `feed` 작업에서 📰-취업정보에 하루 글 하나로 기사 3개를 올린다(전자신문·ZDNet Korea·블로터 RSS, AI가 제목만 보고 고름). 언론사 저작권 때문에 본문·요약은 싣지 않고 제목·링크·생각거리 질문만 쓴다. 하루 한 번은 `news#<서버>#<날짜>` 로 막는다
  - 받는 곳 우선순위 (`tenancy.webhook_for`·`personal_target`): 스터디 채널 웹훅 > DM으로 받기(`solo`, `dm:<디스코드 사용자 ID>`, 봇 토큰으로 DM 채널을 열어 보냄) > 🗂️ 내 미션방(비공개 스레드, `myRoomUrl`) > 기본 웹훅
- `channels/discord.py` 디스코드 메시지 형식과 전송 (채널 웹훅)
- `channels/discord_bot.py` 봇 토큰 REST (채널·포럼·웹훅 생성). 토큰은 SSM `/daily-study-bot/discord-bot-token`
- `channels/hub.py` 커뮤니티 허브 방식: `/허브설정`, 스터디 개설·참여·시작(비공개 채널). 인증은 서버에 글로 올리지 않는다
  - 서버 구조 (`/허브설정`이 역할 @작심러·@직군과 카테고리를 만든다, 예전 구조는 옮겨 줌): 📌 안내(모두, 읽기만) · 💬 커뮤니티(@작심러) · 🧭 직군 라운지(@직군) · 📚 스터디(@작심러, 스터디 채널은 스터디원만) · 🗂️ 내 미션방(사람마다 비공개 스레드, 나와 봇만)
  - `welcome_member`: 직무를 고르면 @작심러 + 직군 역할을 주고(직무를 바꾸면 직군 역할도 바뀜) 내 미션방 스레드를 만든다. 다시 불러도 안전
  - 주간 현황표 `core/board.py`: 자정 판정 때 허브마다 🏆-랭킹 채널의 표 메시지 하나(월~일 결과·합계)를 고친다. 메시지 ID는 `GUILD#<id>`/`BOARD#<월요일 날짜>`, 그 주 첫 판정이나 메시지가 지워졌을 때만 새로 올린다
  - 주간 랭킹: 주간 정리(월 09:07) 때 허브마다 🏆-랭킹 채널에 활동 점수(`points`, 같으면 연속 일수) 상위 10명
- `functions/discord_handler` 슬래시 명령·버튼, 깃허브 웹훅 `/github`, 지메일 연동 `/mail` (Lambda 함수 URL)
- `functions/scheduler_jobs` 아침 미션 08:00 · 리마인드 22:00 · 판정 00:05 · 주간 정리 월 09:07 (Asia/Seoul)
- `infra/` 본 인프라 Terraform. state는 S3 `daily-study-bot/prod.tfstate` (`backend.hcl`)
- `infra/bootstrap/` state 버킷 + GitHub OIDC 배포 역할. state는 같은 버킷의 `daily-study-bot/bootstrap.tfstate`, 변수는 `bootstrap.auto.tfvars` (비밀값 아님, 커밋함)
- `.github/workflows/ci.yml` 테스트 → gitleaks(전체 기록) → main push 시 Lambda 코드 배포, `scripts/register_commands.py` 가 바뀌면 슬래시 명령 자동 등록
- `scripts/` 빌드, 명령 등록, solved.ac 점검, 기존 데이터 이전 `migrate_tenancy.py`, 지메일 Apps Script

## 절대 규칙
- `infra/terraform.tfvars`, `*.tfstate*`, `infra/backend.hcl` 은 비밀값이 들어 있다. **열어서 내용을 출력하지 말고, 커밋하지 않는다.**
- 봇 토큰은 GitHub 시크릿과 SSM에만 둔다. Terraform 변수·tfvars에 넣지 않는다.
- 토큰·키·웹훅 URL을 터미널 출력, 커밋 메시지, 코드, 로그에 쓰지 않는다. 필요하면 사용자에게 직접 입력하라고 안내한다.
- `infra/variables.tf` 의 `project = "daily-study-bot"` 은 바꾸지 않는다 (바꾸면 DynamoDB 테이블이 다시 만들어져 데이터가 사라진다).
- `terraform apply`, `terraform init -migrate-state`, `gh repo create`, `git push` 는 실행 전에 무엇을 하는지 보여 주고 사용자 승인을 받는다.
- `terraform plan` 에 destroy(삭제)나 DynamoDB 교체가 보이면 apply하지 말고 멈춘다.
- 커밋 전 `gitleaks detect -v` 로 비밀값이 없는지 확인한다.
- tfvars에 어떤 키가 있는지 확인할 때는 `grep -c '^\s*키\s*='` 처럼 개수만 센다.

## 작업 방식
- 테스트: `python -m pytest -q` (필요 패키지: `pip install pynacl pytest boto3 "moto[dynamodb]" pillow pillow-heif`). 코드를 바꾸면 항상 돌린다.
- 빌드: `./scripts/build.sh` (Lambda용 Linux 휠을 받는다)
- 인프라 변경(환경변수·IAM·스케줄)은 `build.sh` 후 로컬 `terraform plan` → 승인 → `apply`, 코드 변경은 main push로 배포.
- push 뒤 Actions(test · secrets-scan · deploy)가 초록인지, 명령이 바뀌었으면 등록 로그를 확인한다.
- 외부 API(solved.ac·노션·디스코드)를 새로 쓰는 코드는 테스트의 가짜 객체만 믿지 말고 실제 API로 한 번 확인한다 (solved.ac v4에는 `/search/problem` 이 없다 → `has_solved` 는 `/search/random-problem`).
- 답변과 커밋 메시지는 한국어로. 커밋은 기능별로 나누고 `feat(core): …`, `fix(infra): …`, `docs: …` 형식(Conventional Commits, 제목은 명사형으로 끝내고 마침표 없음).

## 배포 설정 메모
- GitHub OIDC는 immutable subject를 쓴다: sub = `repo:qwerty7878@<ID>/jaksim-bot@<ID>:environment:production`. 배포 역할은 이 값만 믿는다.
- `production` 환경은 main 브랜치만 배포. 변수 `AWS_DEPLOY_ROLE_ARN`(레포), `DISCORD_APP_ID` · `DISCORD_GUILD_ID`(환경), 시크릿 `DISCORD_BOT_TOKEN`(환경).
- 봇 초대 권한은 `channels/discord_bot.py` 의 `INVITE_PERMISSIONS = 395942423632` (채널·역할·웹후크·메시지 관리, 스레드 등). 권한을 바꾸면 이 값으로 초대 링크를 다시 만든다.
- 다른 컴퓨터에서는 `infra/backend.hcl` 을 `backend.hcl.example` 로 다시 만들어 `terraform init -backend-config=backend.hcl`.
