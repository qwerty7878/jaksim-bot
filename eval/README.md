# 면접 채점 평가 도구 (`eval/`)

면접 AI 채점(`core/interview.py`)이 사람 판단과 얼마나 맞는지, 얼마나 흔들리는지, 얼마나 빠른지를 잰다.
로컬에서만 쓴다. `scripts/build.sh` 는 `core`·`channels`·`data` 만 복사하므로 Lambda 패키지에는 들어가지 않는다.

## 파일

| 파일 | git | 내용 |
|---|---|---|
| `dataset.jsonl` | **제외** | 평가 데이터 (답변 원문). 레포가 공개라 올리지 않는다 |
| `dataset.example.jsonl` | 포함 | 형식 예시 |
| `results/` | **제외** | 실행마다 호출별 기록 (점수·시간·오류. 답변 원문과 AI 피드백은 남기지 않음) |
| `baselines/dev.json`, `baselines/test.json` | 포함 | 기준값. split마다 따로. 답변 원문 없이 답변 id별 점수만 |
| `experiments.md` | 포함 | 시도마다의 측정 결과 (측정한 값만) |
| `dataset.py` · `metrics.py` · `run.py` · `rescore.py` · `label.py` | 포함 | 형식 검사 · 지표 · 측정 · 저장된 결과로 재계산 · 사람 채점 입력 |

## 데이터 형식

한 줄에 답변 하나.

```json
{"id": "d001", "split": "dev", "question": "cs_basic:1", "answer": "...",
 "human_keys": ["충족", "부분", "미충족"], "human_pass": true, "source": "", "note": ""}
```

- `question`: `cs_basic:<번호>` (`data/cs_basic.json`) 또는 `cs_advanced:<번호>` (노션 CS 질문 DB의 '번호')
- `human_keys`: 그 질문의 채점 핵심 순서대로 `충족` / `부분` / `미충족`. 아직 안 채웠으면 `null`
- `human_pass`: 면접에서 통과시킬 답인지 `true` / `false`. 아직 안 채웠으면 `null`
- `split`: `dev` 는 조정·모델 비교용, `test` 는 최종 확인용. **같은 질문이 두 split에 같이 있으면 검사에서 막는다**
  (test가 조정 결과를 미리 보지 않도록 질문 단위로 나눈다)

## 사람 채점

```bash
python -m eval.label             # 빈 칸만 차례로. AI 점수는 보여 주지 않는다
python -m eval.label --split dev
python -m eval.label --redo d003
python -m eval.label --pass-only --split dev   # 합격 여부만
```

- `--pass-only`: 답변마다 "이 답변에 틀렸거나 빠진 내용이 있나요?"를 먼저 보여 주고, 채점 핵심은 `[정답 참고]` 로만 보여 준다.
  합격 여부는 **1=불합격, 2=합격** (y/n은 받지 않음). 끝에 합격·불합격 개수를 보여 주고 `2` 를 눌러야 저장한다.
  저장 전에는 파일을 바꾸지 않는다. `human_keys` 는 그대로 둔다. 합격 일치율 기준값은 `human_pass` 만 있으면 저장된다.
- AI 채점 결과는 어디에도 보여 주지 않는다.
- 입력 앞뒤 공백은 무시한다. `b` = 이전 답변으로 돌아가 다시 입력, `s` = 건너뛰기, `q` = 끝.

JSONL 파일을 직접 고쳐도 된다. 채운 뒤 `python -c "from eval import dataset as d; r=d.load(); d.validate(r); print(d.progress(r))"` 로 형식을 확인한다.

## 측정

```bash
python -m eval.run --split dev                          # 호출 수만 보여 줌 (AI 호출 없음)
python -m eval.run --split dev --limit 2 --repeats 1 --yes   # 키·연결 점검 (2번 호출)
python -m eval.run --split dev --yes --save-baseline    # dev 기준값
python -m eval.run --split test --final --yes --save-baseline  # test 기준값: 최종 확인 때만
```

- 운영과 같은 함수 `reference_for` → `build_grade_prompt` → `review.ask_ai` → `grade_view` 를 그대로 부른다.
  노션 조회는 미리 해 두고 AI 호출 시간만 잰다.
- 필요한 환경변수: `OPENAI_API_KEY` 또는 `GEMINI_API_KEY`. `cs_advanced` 질문이 있으면 `NOTION_TOKEN`, `NOTION_CS_DB_ID`.
  운영과 같은 모델로 재려면 `AI_PROVIDERS`, `OPENAI_MODEL`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL` 도 운영 값으로 맞춘다.
  실제로 쓴 값은 결과 파일의 `environment` 에 남는다.
- 화면에는 답변별 AI 점수를 내지 않는다 (사람 채점이 끌려가지 않게). 답변별 점수·합격 여부는 `results/` 파일에만 남는다.
- 사람 채점을 나중에 채웠으면 AI를 다시 부르지 않고 저장된 결과로 계산한다:
  `python -m eval.rescore --latest dev` (split 전체를 잰 결과라면 `--save-baseline` 으로 기준값 저장).
  측정 뒤 답변 원문이 바뀐 줄은 해시로 알아내 계산에서 뺀다.
- `test` split은 `--final` 없이는 돌지 않는다. 기준값은 사람 합격 판정이 모두 채워졌을 때만 저장하고, 있으면 `--overwrite` 없이 덮어쓰지 않는다.

## 지표

| 지표 | 정의 |
|---|---|
| `pass_agreement` | 채점 한 번 한 번의 합격 판정(점수 ≥ `INTERVIEW_PASS_SCORE`, 기본 70)이 사람 `human_pass` 와 같은 비율. 운영은 한 번만 채점하므로 주 지표 |
| `pass_agreement_majority` | 답변별 반복 채점의 다수결 판정과 사람 판정의 일치율 (참고) |
| `false_pass_calls` / `false_fail_calls` | 사람은 불합격인데 AI 합격 / 사람은 합격인데 AI 불합격인 호출 수 |
| `score_std_mean` / `score_std_max` | 같은 답변을 `--repeats` 번(기본 5) 채점한 점수의 표준편차(모집단)의 평균 / 최댓값 |
| `score_range_mean` | 같은 답변 점수의 (최고 − 최저) 평균 |
| `pass_flip_rows` | 반복 채점에서 합격·불합격이 갈린 답변 수 |
| `seconds_mean` / `p50` / `p95` | 성공한 호출의 응답 시간(초). 대체 AI로 넘어간 시간도 포함 |
| `failed_calls` / `errors` | 채점에 실패한 호출 수와 오류 종류 |

`human_keys`(핵심별 충족 여부)는 1단계 채점기가 핵심별 판정을 내지 않아 아직 지표에 쓰지 않는다. 2단계(항목별 채점)에서 쓴다.

## 해설 검색 실험 (3단계, `eval/rag/`)

불합격 답변에 붙일 해설의 근거 문단을 찾는 검색을 로컬에서 비교한다. 운영(Lambda)에는 들어가지 않는다.

- 자료: MIT 라이선스 저장소 두 곳만 ([SOURCES.md](rag/SOURCES.md)). 원문·임베딩·후보·정답 표시는 `eval/rag_data/`(git 제외)에만 둔다.
- 환경: `python3 -m venv .venv-eval && .venv-eval/bin/pip install -r requirements-rag.txt` (모델 `BAAI/bge-m3` 는 처음 실행 때 약 2.3GB 내려받음)
- 자료 받기: 두 저장소를 `eval/rag_data/src/` 에 clone 하고 SOURCES.md의 커밋으로 맞춘다.
- 만들기: `.venv-eval/bin/python -m eval.rag.build` → 제목 단위 구역으로 나누고, 같은 파일의 이어진 구역을 묶어
  청크 A(300자)·B(800자) 두 가지로 임베딩(LangChain `InMemoryVectorStore`). 핵심마다 두 설정의 상위 3개 구역,
  키워드 검색(BM25) 상위 구역, 구역 단위 임베딩 상위 구역을 모아 정답 후보를 만든다.
- 정답 표시: `python3 -m eval.rag.label` (표준 라이브러리만). 후보는 섞인 순서로 제목과 본문 일부만 보이고 검색 방식·순위는 숨긴다.
  핵심 하나를 정할 때마다 `gold.progress.json` 에 자동 저장되고, 다시 실행하면 이어서 한다. 전부 표시하면 "저장할까요? y=저장, n=계속 수정" 에서 y일 때만 `gold.json` 을 쓴다.
- 지금 쓰는 정답: `python3 -m eval.rag.judge --yes` (GPT·Gemini 교차 판정, 유료, 재시도 포함 최대 60회) →
  `python3 -m eval.rag.gold_ai` (호출 없음, 엄격·넓음 두 기준의 정답과 A·B 적중률).
  **AI 2종의 판정으로 만든 정답이며 사람 검수는 하지 않음.** 핵심의 내용이 빠진 구역은 원문 점검(`rag/gold_review.json`, Claude)으로 뺐다.
  기록은 [experiments.md](experiments.md). 일부를 사람이 y/n으로 확인하는 `eval.rag.check` 는 중간에 멈춰 결과를 쓰지 않는다.
- 해설 보기 색인: `.venv-eval/bin/python -m eval.rag.export` → `eval/rag_data/explain_index.json` (CS 기본 질문 120개·핵심 409개의 상위 3개 청크, 호출 없음).
  `python3 scripts/load_explain_index.py` (미리보기) → `--apply` 로 DynamoDB에 새 키(`EXPLAIN#<버전>#…`)만 추가한다. 이미 있는 항목은 고치지 않는다.
  질문 은행의 핵심 문장이나 색인을 바꾸면 `core/explain.py` 의 `INDEX_VERSION` 을 올리고 다시 만들어 넣는다.
- 해설 예시: `python3 -m eval.rag.examples --yes --max-calls 20` (유료)
- 핵심 20개는 `eval/rag/keys.json`. 정답은 구역 단위라 청크 크기와 무관하게 채점한다: 상위 3개 청크 중 하나라도 정답 구역에 걸치면 적중.
