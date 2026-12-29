# 작심삼백일 (jaksim-bot)

취준 스터디에서 구글 시트에 각자 체크하고 서로 인증을 확인하던 방식의 문제를 풀려고 만들었다.
사람이 일일이 확인하다 보니 **확인이 누락**되고, 하지 않은 일을 했다고 적는 **거짓 인증**도 걸러내기 어려웠다.
그래서 봇이 매일 미션을 보내고, 커밋·풀이 기록·AI 채점·노션·인증 사진 같은 **증거를 확인했을 때만 완료로 처리**한다.

디스코드에서 쓰는 봇이고, 개발 직무의 기본 미션은 백준 3 · SQL 1 · 면접 질문 3 · 습관 4개다 (직무와 `/설정`에 따라 달라진다).

> AWS 리소스 이름은 `daily-study-bot` 이다 (`infra/variables.tf` 의 `project`). 바꾸면 DynamoDB 테이블이 다시 만들어져 데이터가 사라진다.

## 기능

| 명령 | 하는 일 |
|---|---|
| `/시작` | 버튼으로 백준 아이디·직무·연동(깃허브·노션·지메일)을 설정하는 체크리스트 |
| `/등록 백준아이디 [기준티어]` | 백준 아이디를 등록하고 추천 기준 티어를 정한다 |
| `/설정` | 알고리즘·SQL·면접 개수, 기본 습관, 기상 시각, 혼자 하기(DM)를 정한다 |
| `/확인` | solved.ac·노션을 지금 다시 확인해 오늘 미션을 체크한다 |
| `/인증 종류 [사진] [링크] [내용]` | 기상·운동·스크랩·1일1지원·자격증 공부·스터디모임을 사진이나 링크로 인증하면 AI가 확인한다 |
| `/면접답변 종류` | 오늘의 면접 질문(인성·CS 기본·CS 심화·직무)에 답하면 AI가 채점 (70점 이상 통과) |
| `/깃허브 저장소` | 백준허브 저장소를 연결해 커밋으로 자동 체크 + AI 코드 리뷰 + SQL 미션 |
| `/자격증` | 시험 일정을 등록해 접수·시험·발표 디데이를 받는다 |
| `/지원설정 [db주소] [하루목표]` | 노션 지원 현황 DB를 연결하고 하루 지원 목표(0~5)를 정한다 |
| `/지원` | 노션 지원 현황을 보여 주고 오늘 미션의 지원 항목을 갱신한다 |
| `/스크랩설정 [db주소]` | 노션 기사 스크랩 DB를 만들거나 연결한다 |
| `/메일연결` | 지메일의 채용 메일로 노션 지원 현황을 자동 기록하는 연결 코드를 받는다 |
| `/스터디 [채널웹훅]` | 이 서버 스터디의 내 역할·인원 확인, 스터디장은 알림 채널 변경 |
| `/허브설정` | (관리자) 서버에 채널·역할·스터디 모집·랭킹 채널을 만든다 |
| `/탈퇴 확인` | 내 기록을 모두 지운다 |
| `/ping` | 연결 확인 |

- **직무별 미션 팩** (`core/jobs.py`, `core/packs.py`): 개발 · 기획·마케팅 · 디자인 · 경영·금융 · 공기업·공무원.
  예를 들어 프론트엔드는 SQL 미션과 자바·스프링 CS 질문을 빼고, 개발이 아닌 직무는 알고리즘·CS 없이 인성 면접과 직무 면접(공기업·공무원은 인성만)을 받는다.
- **완료 확인 방식**
  - 알고리즘: 깃허브를 연결했으면 백준허브 커밋(웹훅), 아니면 solved.ac 맞은 문제
  - SQL(프로그래머스): 공개 API가 없어 깃허브를 연결한 사람만 받는다
  - 면접: AI 채점 70점 이상. 70점 미만인 질문은 3일 뒤부터 다시 나온다
  - 습관: 미션의 **[인증]** 버튼(또는 `/인증`)으로 기상·운동은 사진, 기사 스크랩은 링크와 요약. 스크랩은 노션 글로도 된다
  - 1일1지원: 오늘 받은 지원 완료 메일, 오늘 노션 지원 현황에 추가한 회사('제출 여부' 열이 있으면 체크한 곳만), 또는 `/인증` 사진
  - 마감 하루 전·당일 지원서: 노션 표에 '마감일'과 '제출 여부' 열이 있을 때만 미션으로 나오고, 제출을 체크하면 완료
- **스터디**: `/허브설정`을 한 서버에서는 스터디를 여러 개 개설하고 모집할 수 있다.
- **AI 호출 한도(1인 하루)**: 무료 20회 · 프로 100회. 메일 분류 40회와 해설 보기 5회는 따로 센다.
- **개인정보**: 스터디 채널 메시지에는 회사 이름을 넣지 않는다(개수만). 메일 본문은 저장하지 않는다.

### 공부하러 가기

CS 질문이 있는 날에는 미션 상자 아래에 **📚 공부하러 가기** 버튼이 따로 붙는다. 누르면 아직 통과하지 못한 CS 질문마다 읽을 글의 링크를 본인에게만 보여 준다. 개발 직군은 개발 라운지의 분야별 **[CS 자료]** 글로 바로 이동한다.
CS 기본은 공개 저장소의 글(`data/study_links.json`), CS 심화는 노션 페이지이고, 구글 검색 링크를 함께 준다. AI는 부르지 않는다.
글은 검색으로 고른 뒤 AI가 제목과 소제목을 보고 바로잡은 것으로, 사람이 하나씩 검수하지는 않았다.

### 해설 보기

CS 기본 질문에서 통과하지 못하면 채점 결과 아래에 **📖 해설 보기** 메뉴가 붙는다. 궁금한 채점 핵심을 하나 고르면,
공개 자료에서 찾아 둔 글만 근거로 쓴 해설을 본인에게만 보여 준다 (`core/explain.py`).

미리 해 두는 일 (로컬, `eval/rag/`)
1. MIT 라이선스 저장소 2곳의 글을 나누고 임베딩한다 ([출처와 라이선스](eval/rag/SOURCES.md)).
2. CS 기본 질문 120개의 채점 핵심 409개마다 가까운 글 조각을 3개씩 찾아 DynamoDB에 넣는다.

메뉴를 골랐을 때 (Lambda)
1. 하루 5회 한도를 확인하고, 고른 핵심의 글 조각을 DynamoDB에서 읽는다.
2. AI가 핵심을 설명하는 근거 하나를 골라 원문 인용과 해설을 쓴다.
3. 인용이 그 글에 그대로 있는지 코드로 확인한다. 근거가 부족하거나 인용이 없으면 해설을 보여 주지 않는다.
4. 해설과 함께 인용, 출처 링크, MIT 고지를 보여 준다.

AI가 응답하지 않거나 인용을 확인하지 못하면 횟수를 돌려준다. AI가 "근거 부족"으로 답한 경우는 돌려주지 않는다.
코드로 확인하는 것은 인용까지다. 해설 문장이 근거를 벗어나지 않게 하는 일은 프롬프트에 맡기므로 틀릴 수 있다.

### 스케줄 (Asia/Seoul, EventBridge Scheduler)
| 시각 | 작업 |
|---|---|
| 07:40 | 기술블로그 새 글을 요약해 개발 라운지에 게시, IT·산업 기사 3개의 제목과 링크를 📰-취업정보에 게시 |
| 08:00 | 아침 미션 생성·전송 |
| 22:00 | 미션이 남은 사람에게만 리마인드 (solved.ac·노션 다시 확인 후) |
| 00:05 | 어제 미션 판정, 연속 기록 갱신, 결과 요약 |
| 월 09:07 | 주간 정리와 랭킹 |

자정 판정 뒤에는 🏆-랭킹 채널의 **주간 현황표**도 바뀐다. 서버 사람들의 월~일 결과(전부·일부·안 함)와 합계를 한 메시지에 모으고, 매일 새로 올리지 않고 같은 메시지를 고친다.

## LangChain을 쓴 곳과 쓰지 않은 곳

| 단계 | 어디서 | 쓴 것 |
|---|---|---|
| 문서 나누기 | 로컬 `eval/rag/build.py` | LangChain `RecursiveCharacterTextSplitter`, `Document` |
| 임베딩 | 로컬 `eval/rag/build.py`, `export.py` | LangChain `HuggingFaceEmbeddings` (`BAAI/bge-m3`) |
| 검색 (청크 크기 비교 실험) | 로컬 `eval/rag/build.py` | LangChain `InMemoryVectorStore` |
| 검색 (봇에 넣을 색인) | 로컬 `eval/rag/export.py` | 위에서 저장한 임베딩으로 NumPy 유사도 계산 |
| 해설 만들기 | 실제 봇 `core/explain.py` | LangChain 없음. DynamoDB 읽기와 AI API 직접 호출 |

실제 봇에 LangChain을 넣지 않은 이유
- **실시간 검색이 필요 없다.** 해설할 핵심이 409개로 정해져 있어 검색을 미리 끝낼 수 있다. 봇은 질문 번호로 결과를 읽기만 한다.
- **임베딩 모델을 Lambda에서 돌리기 어렵다.** `bge-m3`는 내려받는 크기가 약 2.3GB인데 이 함수의 메모리는 512MB다.
- **남는 일이 AI 호출 한 번이다.** 대체 AI로 넘기기, 시간 제한, 인용 확인은 채점에 쓰던 코드와 짧은 검사로 처리해 의존성을 늘리지 않았다.

## 실험 요약

측정한 값만 적었다. 표본이 작아 **일반적인 성능으로 볼 수 없다.**

### 면접 채점: 항목별 채점을 시도했지만 도입하지 않음

사람의 합격·불합격 판정과 AI 채점을 비교했다. 같은 답변을 3번씩 채점해 다수결로 셌다.

| 채점 방식 | 데이터 | 사람과 일치 | 잘못 합격 | 잘못 불합격 |
|---|---|---|---|---|
| 현재 채점기 | dev 24개 | 21/24 | 0/13 | 3/11 |
| 항목별 채점 (잘못 불합격이 가장 적었던 규칙) | dev 24개 | 22/24 | 1/13 | 1/11 |
| 현재 채점기 (최종 확인 1회) | test 12개 | 9/12 | 0/5 | 3/7 |

- **결정**: 항목별 채점은 "잘못 합격 0 유지" 목표를 지키지 못했고, 잘못 합격된 답도 시도마다 달라 현재 채점기를 유지했다.
- **한계**: 답변 36개는 모두 AI가 쓴 초안이고, 사람 채점자는 1명, 채점 모델은 1개다. 항목별 채점은 test로 재지 않았다.

### 해설 검색: 글 조각 크기 300자와 800자 비교

핵심 20개로 상위 3개 조각이 정답 구역에 걸치는지 쟀다. 정답 구역이 남지 않은 10개를 빼고 **10개로만** 계산했다.

| 정답 기준 | 300자 | 800자 |
|---|---|---|
| 엄격 (AI 2종이 모두 고름) | 9/10 | 10/10 |
| 넓음 (하나라도 고름) | 10/10 | 10/10 |

- **결정**: 두 크기는 비슷했다. 앞뒤 문맥이 함께 들어오고 조각 수가 적은 800자를 골랐다. 더 정확해서 고른 것이 아니다.
- **한계**: 정답은 AI 2종의 판정으로 만들고 다른 AI가 원문과 대조한 것으로, **사람 검수는 하지 않았다.** 800자는 가져오는 글이 더 길어 정답에 걸치기 쉽다.
- **해설 예시**: 핵심 13개로 만들어 보니 7개는 해설이 나왔고, 6개는 근거 부족으로 만들지 않았다. 실제 사용자의 이용 결과나 학습 효과는 재지 않았다.

자세한 기록
- [면접 채점 실험 보고서](docs/interview-grading-experiment.md)
- [시도별 측정 기록](eval/experiments.md)
- [평가 도구 사용법](eval/README.md)

## 구조

```
core/                      채널과 무관한 로직 (미션, 판정, 면접 채점, 코드 리뷰, 스터디·역할·한도, 노션·solved.ac·메일)
channels/                  디스코드 메시지 모양과 전송, 봇 REST, 커뮤니티 허브
functions/discord_handler  슬래시 명령·버튼, 깃허브 웹훅(/github), 지메일 연동(/mail) (Lambda 함수 URL)
functions/scheduler_jobs   07:40 · 08:00 · 22:00 · 00:05 · 월 09:07 작업
infra/                     본 인프라 Terraform (state는 S3)
infra/bootstrap/           state 버킷 + GitHub Actions OIDC 배포 역할 (state도 같은 S3 버킷)
scripts/                   빌드, 명령 등록, solved.ac 점검, 데이터 이전, 지메일 Apps Script
tests/                     로컬 테스트 (네트워크·AWS 없이)
data/                      SQL 문제 목록, CS 기본·인성 질문
eval/                      면접 채점 평가와 해설 검색 실험 (로컬 전용, Lambda에 배포하지 않음)
docs/                      실험 보고서
```

## 개발

```bash
python -m venv .venv && source .venv/bin/activate
pip install pynacl pytest boto3 "moto[dynamodb]"
python -m pytest -q        # 291개 (2026-12-26 기준. LangChain이 없으면 1개는 건너뜀)
```

해설 검색 실험까지 돌리려면 별도 환경을 쓴다.
```bash
python3 -m venv .venv-eval && .venv-eval/bin/pip install -r requirements-rag.txt
.venv-eval/bin/python -m pytest -q tests/test_rag.py
```

### 배포 흐름
- **코드 변경**: main에 push → GitHub Actions가 테스트 → gitleaks(전체 기록) → Lambda 코드 교체.
  `scripts/register_commands.py` 가 바뀐 push면 슬래시 명령도 자동으로 다시 등록한다.
- **인프라 변경**(환경변수·IAM·스케줄): 로컬에서
  ```bash
  ./scripts/build.sh          # Lambda용 Linux 휠 포함 (Docker 불필요)
  cd infra && terraform plan  # 삭제(destroy)나 DynamoDB 교체가 보이면 apply하지 않는다
  terraform apply
  ```
- 커밋 전에는 `gitleaks detect -v` 로 비밀값이 없는지 확인한다.

## 처음 설정 (한 번만)

### 1. 준비물
- Python 3.12, AWS CLI, Terraform 1.10 이상, gh, gitleaks
- 디스코드 앱: Application ID, Public Key, Bot Token (봇 초대 시 `applications.commands` 범위 포함)
- solved.ac 앱 자격증명 (backstage.solved.ac/developer/apps)
- 미션 받을 채널의 웹후크 URL (채널 편집 → 연동 → 웹후크)

### 2. 기반 리소스 (state 버킷 + 배포 역할)
`infra/bootstrap/bootstrap.auto.tfvars` 에 저장소와 OIDC sub 접두사를 넣는다 (비밀값 아님).
```hcl
github_repo            = "<아이디>/jaksim-bot"
github_oidc_sub_prefix = "<아래 명령의 sub_claim_prefix>"
```
```bash
gh api repos/<아이디>/jaksim-bot/actions/oidc/customization/sub   # immutable subject면 repo:<아이디>@<ID>/<저장소>@<ID>
cd infra/bootstrap
terraform init -backend-config="bucket=daily-study-bot-tfstate-<계정ID>" -backend-config="key=daily-study-bot/bootstrap.tfstate" \
  -backend-config="region=ap-northeast-2" -backend-config="encrypt=true" -backend-config="use_lockfile=true"
terraform apply
```
처음 만들 때는 버킷이 아직 없으니 `backend "s3" {}` 를 잠시 빼고 로컬 state로 apply한 뒤, 위 init에 `-migrate-state` 를 붙여 옮긴다.
배포 역할은 `production` 환경에서 돈 잡만 받을 수 있다 (OIDC sub `…:environment:production`).

### 3. 본 인프라
```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # 값 채우기 (깃에 올리지 않음)
cp backend.hcl.example backend.hcl             # bucket을 2번의 tfstate_bucket으로 (깃에 올리지 않음)
terraform init -backend-config=backend.hcl
cd .. && ./scripts/build.sh && cd infra && terraform apply
```
출력의 `discord_interactions_url` 을 디스코드 Developer Portal → General Information → **Interactions Endpoint URL** 에 저장한다.

### 4. GitHub 설정
- Environments → `production`: 배포 브랜치를 `main` 만 허용 (원하면 Required reviewers에 본인 추가)
- Actions 변수 `AWS_DEPLOY_ROLE_ARN` = 2번의 `deploy_role_arn`
- `production` 환경의 시크릿 `DISCORD_BOT_TOKEN`, 변수 `DISCORD_APP_ID` · `DISCORD_GUILD_ID` (명령 자동 등록용)

### 5. 슬래시 명령 등록 (처음 한 번, 이후는 CI가 자동)
```bash
read -s "DISCORD_BOT_TOKEN?봇 토큰: " && export DISCORD_BOT_TOKEN
DISCORD_APP_ID=... DISCORD_GUILD_ID=... python scripts/register_commands.py
```

## 연동 (선택)

- **solved.ac 점검**: `SOLVEDAC_CLIENT_ID=... SOLVEDAC_CLIENT_SECRET=... python scripts/check_solvedac.py 내백준아이디`
- **노션**: notion.so/profile/integrations 에서 내부 통합을 만들고 `infra/terraform.tfvars` 에 `notion_token` 을 넣은 뒤 build → apply.
  - CS 심화 질문: '백엔드 CS 질문' DB의 연결에 통합 추가 (`notion_cs_db_id`)
  - 지원 현황: 각자 DB의 연결에 통합 추가 후 `/지원설정 db주소:<링크>`. 메일 자동 기록을 쓰려면 통합에 '콘텐츠 삽입·업데이트' 권한도 필요
- **지메일**: `/메일연결` 로 코드를 받아 `scripts/gmail_to_jaksim.gs` 의 `CONNECT_CODE` 에 넣고 Apps Script에서 `install` 실행. 15분마다 채용 메일만 보내고, 봇은 회사·전형 단계만 노션에 기록한다.
- **백준허브**: `/깃허브 저장소:아이디/저장소` 후 안내받은 웹훅(`github_webhook_url`)을 그 저장소에 추가.
- **SQL 문제 목록**: `data/sql.json` 의 `problems` 에 `{"id": 프로그래머스_문제번호, "title": "제목"}`. 비어 있으면 SQL 미션은 빠진다.

## 기존 데이터 이전 (스터디 기능 이전에 가입한 사용자)
```bash
python scripts/migrate_tenancy.py --guild-id <디스코드 서버 ID>          # 미리보기
python scripts/migrate_tenancy.py --guild-id <디스코드 서버 ID> --apply  # 반영
```
서버 ID: 디스코드 설정 → 고급 → 개발자 모드 → 서버 우클릭 → 서버 ID 복사. 이전 전에도 미션은 기본 웹훅으로 간다.

## 막힐 때
- **로그**: `aws logs tail /aws/lambda/daily-study-bot-scheduler-jobs --since 10m` (discord-handler도 같은 형식)
- **아침 미션을 바로 보내 보기**:
  ```bash
  aws lambda invoke --function-name daily-study-bot-scheduler-jobs \
    --cli-binary-format raw-in-base64-out --payload '{"job":"morning"}' out.json && cat out.json
  ```
  `{"job":"morning","force":true}` 는 오늘 미션을 새로 뽑아 다시 보낸다. `evening`, `judge`(`"date"` 지정 가능)도 같다.
- **Interactions Endpoint URL 저장이 안 됨**: 로그에 `invalid request signature` 면 tfvars의 Public Key 확인, 로그가 없으면 함수 URL 권한 확인.
- **`No module named 'nacl'` / `_cffi_backend`**: `./scripts/build.sh` 다시 실행 후 apply.
- **Actions 배포가 `Not authorized to perform sts:AssumeRoleWithWebIdentity`**: OIDC sub 접두사(`bootstrap.auto.tfvars`)와 `production` 환경 이름 확인.
- **solved.ac 자동 확인이 안 됨**: 채점 후 반영까지 몇 분 걸린다. `/확인` 으로 다시 확인.

## 키 관리
- `infra/terraform.tfvars`, `infra/backend.hcl`, `*.tfstate*` 는 깃에 올리지 않는다 (`.gitignore`).
- 토큰·키·웹훅 URL은 코드, 커밋 메시지, 로그에 쓰지 않는다. CI에는 장기 액세스 키 없이 OIDC 역할만 쓴다.
