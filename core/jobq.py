"""직무 면접 질문 생성 (개발 외 직무, 데이터·인프라 등). 채널과 무관.

직무마다 하루 한 문제를 AI가 만들고 저장해 두어, 같은 직무 사용자는 같은 질문을 받는다(비용 1회).
문제 은행이 생기면 이 대신 은행에서 뽑으면 된다.
"""

import datetime as dt
import json

from core.jobs import JOBS

SPEC = {"title": "string", "key": "array", "category": "string"}


def build_prompt(job: str, day: dt.date, recent: list[str]) -> str:
    seen = "\n".join(f"- {t}" for t in recent[-20:]) or "- (없음)"
    return f"""너는 {JOBS[job]['label']} 직무 신입 채용 면접관이다. 오늘({day.isoformat()}) 연습할 직무 면접 질문 1개를 만들어라. 한국어로.

[조건]
- 신입이 실제 면접에서 받을 법한 직무 이해·실무 상황·사례 질문 (인성 질문, 회사 특정 질문은 제외)
- title: 질문 한 문장
- key: 좋은 답에 들어가야 할 핵심 3개 (각 한 문장, 채점 기준으로 쓰인다)
- category: 질문 분야 (예: 직무 이해, 실무 상황, 지표·분석, 도구)
- 아래 최근 질문과 겹치지 않게

[최근 질문]
{seen}"""


def todays_job_question(repo, ask, job: str, day: dt.date) -> dict | None:
    """저장된 오늘 질문이 있으면 그대로, 없으면 만들어 저장. 실패하면 None (미션에서 이 항목만 빠진다)"""
    if job not in JOBS:
        return None
    cached = repo.get_job_question(job, day)
    if cached:
        return cached
    try:
        q = ask(build_prompt(job, day, repo.recent_job_questions(job)), spec=SPEC)
    except Exception as e:  # AI가 막혀도 아침 미션은 나가야 한다
        print(json.dumps({"level": "error", "jobq": job, "error": repr(e)[:200]}))
        return None
    title = (q.get("title") or "").strip()
    key = [str(k).strip() for k in (q.get("key") or []) if str(k).strip()][:3]
    if not title or not key:
        return None
    item = {"track": "job", "id": int(day.strftime("%Y%m%d")), "title": title, "key": key,
            "category": (q.get("category") or "").strip(), "job": job}
    repo.save_job_question(job, day, item)
    return item
