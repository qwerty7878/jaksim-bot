# 작심삼백일 (jaksim-bot)

취준 스터디용 디스코드 봇. 매일 미션(백준 3 + SQL 1 + 면접 3)을 보내고, 백준허브 커밋·AI 채점으로 완료를 자동 판정한다.
서비스 이름은 "작심삼백일", 레포는 `jaksim-bot`. 기획서: https://claude.ai/artifact/N6s3H4zjkqwGfy1xZjE4GW

## 구조
- `core/` 채널과 무관한 로직 (미션, 판정, 면접 채점, 스터디·역할·한도 `tenancy.py`, 저장소 `repo.py`)
- `channels/discord.py` 디스코드 메시지 형식과 전송
- `functions/discord_handler` 슬래시 명령·깃허브 웹훅 (Lambda 함수 URL)
- `functions/scheduler_jobs` 아침 미션 08:00 · 리마인드 22:00 · 판정 00:05 (Asia/Seoul)
- `infra/` 본 인프라 Terraform (state는 S3), `infra/bootstrap/` state 버킷 + GitHub OIDC 배포 역할
- `.github/workflows/ci.yml` 테스트 → gitleaks → main push 시 Lambda 코드만 배포

## 절대 규칙
- `infra/terraform.tfvars`, `*.tfstate*`, `infra/backend.hcl` 은 비밀값이 들어 있다. **열어서 내용을 출력하지 말고, 커밋하지 않는다.**
- 토큰·키·웹훅 URL을 터미널 출력, 커밋 메시지, 코드, 로그에 쓰지 않는다. 필요하면 사용자에게 직접 입력하라고 안내한다.
- `infra/variables.tf` 의 `project = "daily-study-bot"` 은 바꾸지 않는다 (바꾸면 DynamoDB 테이블이 다시 만들어져 데이터가 사라진다).
- `terraform apply`, `terraform init -migrate-state`, `gh repo create`, `git push` 는 실행 전에 무엇을 하는지 보여 주고 사용자 승인을 받는다.
- `terraform plan` 에 destroy(삭제)나 DynamoDB 교체가 보이면 apply하지 말고 멈춘다.
- 커밋 전 `gitleaks detect -v` 로 비밀값이 없는지 확인한다.

## 작업 방식
- 테스트: `python -m pytest -q` (필요 패키지: `pip install pynacl pytest boto3 "moto[dynamodb]"`). 코드를 바꾸면 항상 돌린다.
- 빌드: `./scripts/build.sh` (Lambda용 Linux 휠을 받는다)
- 인프라 변경은 로컬 `terraform apply`, 코드 변경은 main push로 배포.
- 답변과 커밋 메시지는 한국어로.
