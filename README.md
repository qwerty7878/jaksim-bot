# daily-study-bot

취준 스터디용 디스코드 봇. 매일 미션을 보내고, 증거가 확인될 때만 완료로 인정한다.

## 구조

```
core/        채널과 무관한 로직 (디스코드 코드 없음)
functions/   Lambda 진입점 (디스코드 등 채널 어댑터)
infra/       Terraform
scripts/     빌드, 슬래시 명령 등록
tests/       로컬 테스트
data/        문제 목록 등 정적 데이터
prompts/     AI 프롬프트
```

## 1주차 ①~③: `/ping` 연결하기

### 0. 준비물
- Python 3.12, AWS CLI, Terraform 1.6 이상
- AWS 자격 증명 (`aws configure` 또는 `aws sso login`)
- 디스코드 앱: Application ID, Public Key, Bot Token
- 테스트용 디스코드 서버 ID

### 1. 로컬 테스트
```bash
python -m venv .venv && source .venv/bin/activate
pip install pynacl pytest boto3 "moto[dynamodb]"
python -m pytest -q        # 모두 passed 가 나오면 성공 (현재 78개)
```

### 2. 빌드
```bash
./scripts/build.sh         # build/discord_handler 생성 (Linux용 PyNaCl 포함)
```

### 3. 배포
```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # 값 채우기
terraform init
terraform validate
terraform apply
```
출력되는 `discord_interactions_url`을 복사해 둔다.

### 4. 디스코드에 주소 등록
Developer Portal > General Information > **Interactions Endpoint URL** 에 붙여 넣고 저장.
디스코드가 테스트 요청을 보내 서명 검증을 확인한다. 저장되면 연결 성공.

### 5. `/ping` 명령 등록
```bash
export DISCORD_APP_ID=...
export DISCORD_BOT_TOKEN=...
export DISCORD_GUILD_ID=...
python scripts/register_commands.py
```

### 6. 확인
테스트 서버에서 `/ping` 입력 → "pong 🏓" 응답.

## 1주차 ④~⑥: `/등록`과 매일 08:00 문제 추천

### 1. 미션 받을 채널의 웹후크 만들기
디스코드 테스트 서버 → 미션 받을 채널의 톱니바퀴(채널 편집) → **연동** → **웹후크** → 새 웹후크 → **웹후크 URL 복사**
`infra/terraform.tfvars`에 추가 (토큰처럼 비밀값이니 채팅·깃에 올리지 않기):
```hcl
discord_webhook_url = "복사한 웹후크 URL"
```

### 2. (선택) SQL 문제 목록 채우기
`data/sql.json`의 `problems`에 프로그래머스 SQL 고득점 Kit 문제를 넣는다. 비어 있으면 SQL 미션은 건너뛴다.
```json
{"problems": [{"id": 문제주소의_lessons_뒤_숫자, "title": "문제 제목"}]}
```

### 3. 로컬에서 solved.ac 연결 확인
```bash
python -c "from core.solvedac import SolvedAcClient as C; c=C(); print(c.get_user_level('내백준아이디')); print(c.search_random('*s4..s3 s#300..')[:2])"
```

### 4. 빌드·배포·명령 등록
```bash
./scripts/build.sh
cd infra && terraform apply && cd ..
python scripts/register_commands.py     # /등록 추가 (DISCORD_* 환경변수 필요)
```

### 5. 확인
- 디스코드에서 `/등록 백준아이디:내아이디` (기준티어는 비우거나 `s3`처럼 입력)
- 아침 8시를 기다리지 않고 바로 실행:
```bash
aws lambda invoke --function-name daily-study-bot-scheduler-jobs \
  --cli-binary-format raw-in-base64-out --payload '{"job":"morning"}' out.json && cat out.json
```
채널에 오늘의 미션이 오면 성공.

## 막힐 때
- **scheduler-jobs 로그**: `aws logs tail /aws/lambda/daily-study-bot-scheduler-jobs --since 10m`
- **`/등록`이 "응답하지 않았어요"**: discord-handler 로그 확인. solved.ac 응답이 늦으면 3초 제한에 걸릴 수 있음.
- **4번에서 저장이 안 됨**: CloudWatch 로그(`/aws/lambda/daily-study-bot-discord-handler`) 확인.
  - 로그가 아예 없으면 함수 URL 접근 권한 문제. `terraform apply`가 권한까지 만들었는지 확인하고, 그래도 403이면 Lambda 콘솔 > 구성 > 함수 URL에서 인증 유형 NONE과 리소스 정책을 확인한다.
  - 로그에 `invalid request signature`가 있으면 tfvars의 Public Key가 맞는지 확인.
  - `No module named 'nacl'` 또는 `_cffi_backend` 오류면 `./scripts/build.sh`를 다시 실행하고 apply.
- **`/ping`이 안 보임**: 봇을 서버에 초대할 때 `applications.commands` 범위를 넣었는지 확인.

## 키 관리
봇 토큰, API 키는 코드와 깃에 올리지 않는다. 다음 단계에서 SSM Parameter Store로 옮긴다.


## 초기설정: GitHub 저장소 · CI/CD · state를 S3로 (한 번만)

1. **비밀값 검사 후 저장소 만들기**
   ```bash
   brew install gitleaks
   git init && git add .
   git status --short | grep -E "tfvars|tfstate|backend.hcl$" && echo "⚠️ 비밀 파일이 올라감" || echo "OK"
   git commit -m "init" && git branch -M main
   gitleaks detect -v      # 커밋된 내용만 검사. "no leaks found" 가 나와야 push
   gh repo create jaksim-bot --public --source . --push   # 또는 깃허브에서 만들고 remote 추가
   ```
2. **기반 리소스 만들기** (state 버킷 + 배포 역할)
   ```bash
   cd infra/bootstrap
   terraform init && terraform apply -var github_repo=<아이디>/jaksim-bot
   ```
3. **본 인프라 state를 S3로 옮기기**
   ```bash
   cd .. && cp backend.hcl.example backend.hcl   # bucket 을 2번 출력값으로 수정
   terraform init -migrate-state -backend-config=backend.hcl   # "yes"
   terraform plan    # No changes 가 나오면 성공
   ```
4. **깃허브 설정**: Settings → Environments → `production` 만들기(Required reviewers에 본인 추가 권장),
   Settings → Secrets and variables → Actions → **Variables** 에 `AWS_DEPLOY_ROLE_ARN` = 2번 출력값
5. 이후 main에 push하면 테스트 → 비밀값 검사 → Lambda 코드 배포가 자동으로 돈다.
   환경변수·IAM·스케줄을 바꿀 때만 로컬에서 `scripts/build.sh && terraform apply`.
