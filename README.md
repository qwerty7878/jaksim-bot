# 작심삼백일 (jaksim-bot)

취준 스터디용 디스코드 봇. 매일 미션(백준 3 + SQL 1 + 면접 질문 3 + 지원 일정)을 보내고, 증거가 확인될 때만 완료로 인정한다.
완료 확인은 백준허브 커밋, solved.ac 맞은 문제, AI 면접 채점, 노션 지원 현황으로 자동으로 한다.

> AWS 리소스 이름은 `daily-study-bot` 이다 (`infra/variables.tf` 의 `project`). 바꾸면 DynamoDB 테이블이 다시 만들어져 데이터가 사라진다.

## 기능

| 명령 | 하는 일 |
|---|---|
| `/시작` | 버튼으로 백준 아이디·목표·연동(깃허브·노션·지메일)을 설정하는 체크리스트 |
| `/등록 백준아이디 [기준티어]` | 백준 아이디를 등록하고 추천 기준 티어를 정한다 |
| `/확인` | solved.ac·노션을 지금 다시 확인해 오늘 미션을 체크한다 |
| `/면접답변 종류` | 오늘의 면접 질문(인성·CS 기본·CS 심화)에 답하면 AI가 채점 (70점 이상 통과) |
| `/깃허브 저장소` | 백준허브 저장소를 연결해 커밋으로 자동 체크 + AI 코드 리뷰 + SQL 미션 |
| `/지원설정 [db주소] [하루목표]` | 노션 지원 현황 DB를 연결하고 하루 지원 목표(0~5)를 정한다 |
| `/지원` | 노션 지원 현황을 보여 주고 오늘 미션의 지원 항목을 갱신한다 |
| `/메일연결` | 지메일의 채용 메일로 노션 지원 현황을 자동 기록하는 연결 코드를 받는다 |
| `/스터디 [채널웹훅]` | 이 서버 스터디의 내 역할·인원 확인, 스터디장은 알림 채널 변경 |
| `/탈퇴 확인` | 내 기록을 모두 지운다 |
| `/ping` | 연결 확인 |

- **목표별 미션 팩** (`core/packs.py`): 백엔드 · 프론트엔드 · 기타 개발. 프론트엔드는 SQL 미션과 자바·스프링 CS 질문을 뺀다.
- **완료 확인 방식**
  - 알고리즘: 깃허브를 연결했으면 백준허브 커밋(웹훅), 아니면 solved.ac 맞은 문제
  - SQL(프로그래머스): 공개 API가 없어 깃허브를 연결한 사람만 받는다
  - 지원: 노션에서 제출 체크 · 하루 목표 수만큼 지원
- **스터디**: 디스코드 서버마다 스터디가 하나. 가장 먼저 가입한 사람이 스터디장. 요금제별 하루 AI 호출 한도(무료 20 · 프로 100). 메일 분류는 따로 하루 40회.
- **개인정보**: 스터디 채널 메시지에는 회사 이름을 넣지 않는다(개수만). 메일 본문은 저장하지 않는다.

### 스케줄 (Asia/Seoul, EventBridge Scheduler)
| 시각 | 작업 |
|---|---|
| 08:00 | 아침 미션 생성·전송 |
| 22:00 | 미션이 남은 사람에게만 리마인드 (solved.ac·노션 다시 확인 후) |
| 00:05 | 어제 미션 판정, 연속 기록 갱신, 결과 요약 |

## 구조

```
core/                      채널과 무관한 로직 (미션, 판정, 면접 채점, 코드 리뷰, 스터디·역할·한도, 노션·solved.ac·메일)
channels/discord.py        디스코드 메시지 모양과 전송 (core에는 디스코드 코드가 없다)
functions/discord_handler  슬래시 명령·버튼, 깃허브 웹훅(/github), 지메일 연동(/mail) (Lambda 함수 URL)
functions/scheduler_jobs   08:00 · 22:00 · 00:05 작업
infra/                     본 인프라 Terraform (state는 S3)
infra/bootstrap/           state 버킷 + GitHub Actions OIDC 배포 역할 (state도 같은 S3 버킷)
scripts/                   빌드, 명령 등록, solved.ac 점검, 데이터 이전, 지메일 Apps Script
tests/                     로컬 테스트 (네트워크·AWS 없이)
data/                      SQL 문제 목록, CS 기본·인성 질문
```

## 개발

```bash
python -m venv .venv && source .venv/bin/activate
pip install pynacl pytest boto3 "moto[dynamodb]"
python -m pytest -q        # 현재 107개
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
