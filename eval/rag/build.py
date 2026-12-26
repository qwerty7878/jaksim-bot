"""해설 검색 실험: 자료를 청크 크기 두 가지로 임베딩하고, 핵심 20개의 정답 후보를 만든다.

실행 (별도 가상환경, Lambda 빌드에 포함되지 않음):
    .venv-eval/bin/python -m eval.rag.build

만드는 파일 (모두 eval/rag_data/, git 제외):
    sections.json    구역 목록(원문 포함)
    store_<설정>.json 청크 임베딩 (LangChain InMemoryVectorStore)
    retrieval.json   설정별 상위 3개 결과 (정답 표시 뒤 채점에 씀, 표시할 때는 열지 않는다)
    candidates.json  정답 표시용 후보 (섞인 순서, 검색 방식·순위 없음)
유료 API는 부르지 않는다.
"""
import argparse
import hashlib
import json
import os
import time

from eval.rag.bm25 import BM25
from eval.rag.corpus import load_sections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(ROOT, "eval", "rag_data")
MODEL = "BAAI/bge-m3"
CONFIGS = {"A": {"size": 300, "overlap": 50}, "B": {"size": 800, "overlap": 100}}
TOP_K = 3
MIN_CANDIDATES = 6
SECTION_EMBED_CHARS = 1500


def load_keys():
    with open(os.path.join(HERE, "keys.json"), encoding="utf-8") as f:
        keys = json.load(f)["keys"]
    with open(os.path.join(ROOT, "data", "cs_basic.json"), encoding="utf-8") as f:
        bank = {q["id"]: q for q in json.load(f)["questions"]}
    return [{"qid": k["q"], "k": k["k"], "question": bank[k["q"]]["title"],
             "key": bank[k["q"]]["key"][k["k"]]} for k in keys]


def query_text(key: dict) -> str:
    return f"{key['question']} {key['key']}"


def make_chunks(sections, size, overlap):
    """같은 파일의 이어진 구역을 size 글자까지 묶고, 긴 구역은 나눈다.
    청크마다 걸친 구역 id 목록(metadata sections)을 남겨 구역 단위 정답으로 채점한다."""
    from langchain_core.documents import Document
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=size, chunk_overlap=overlap,
        separators=["\n\n", "\n", ". ", "다. ", " ", ""])
    docs, cur, cur_len, cur_file = [], [], 0, None

    def flush():
        nonlocal cur, cur_len
        if cur:
            text = "\n\n".join(f"{title}\n{piece}" for _, title, piece in cur)
            ids = list(dict.fromkeys(sid for sid, _, _ in cur))
            # parts: 청크 안의 어느 글이 어느 구역 것인지 (해설 인용의 출처를 구역까지 밝히는 데 쓴다)
            docs.append(Document(page_content=text, metadata={
                "sections": ids, "parts": [[sid, piece] for sid, _, piece in cur]}))
        cur, cur_len = [], 0

    for s in sections:
        f = (s["source"], s["file"])
        if f != cur_file:
            flush()
            cur_file = f
        for piece in splitter.split_text(s["text"]):
            # 제목 경로를 붙여 짧은 조각도 무슨 내용인지 알 수 있게 한다
            if cur and cur_len + len(piece) > size:
                flush()
            cur.append((s["id"], s["title"], piece))
            cur_len += len(piece)
    flush()
    return docs


def shuffled(ids, salt):
    return sorted(ids, key=lambda sid: hashlib.sha1(f"{salt}:{sid}".encode()).hexdigest())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(DATA, "src"))
    ap.add_argument("--device", default=None, help="cpu / mps (기본: mps가 되면 mps)")
    args = ap.parse_args()

    import torch
    from langchain_core.vectorstores import InMemoryVectorStore
    from langchain_huggingface import HuggingFaceEmbeddings

    device = args.device or ("mps" if torch.backends.mps.is_available() else "cpu")
    os.makedirs(DATA, exist_ok=True)
    sections = load_sections(args.src)
    by_id = {s["id"]: s for s in sections}
    assert len(by_id) == len(sections), "구역 id 중복"
    keys = load_keys()
    print(f"구역 {len(sections)}개, 핵심 {len(keys)}개, 장치 {device}")
    with open(os.path.join(DATA, "sections.json"), "w", encoding="utf-8") as f:
        json.dump(sections, f, ensure_ascii=False)

    emb = HuggingFaceEmbeddings(model_name=MODEL, model_kwargs={"device": device},
                                encode_kwargs={"normalize_embeddings": True, "batch_size": 16})
    queries = [query_text(k) for k in keys]
    qvecs = emb.embed_documents(queries)

    retrieval = {"model": MODEL, "configs": CONFIGS, "top_k": TOP_K, "keys": {}}
    stats = {}
    for name, cfg in CONFIGS.items():
        t = time.time()
        docs = make_chunks(sections, cfg["size"], cfg["overlap"])
        store = InMemoryVectorStore(emb)
        store.add_documents(docs)
        store.dump(os.path.join(DATA, f"store_{name}.json"))
        lens = sorted(len(d.page_content) for d in docs)
        stats[name] = {"chunks": len(docs), "median_chars": lens[len(lens) // 2],
                       "embed_seconds": round(time.time() - t, 1)}
        print(f"설정 {name}: 청크 {len(docs)}개, 중앙 {lens[len(lens)//2]}자, {stats[name]['embed_seconds']}초")
        for key, qv in zip(keys, qvecs):
            hits = store.similarity_search_with_score_by_vector(qv, k=TOP_K)
            retrieval["keys"].setdefault(f"{key['qid']}:{key['k']}", {})[name] = [
                {"sections": d.metadata["sections"], "score": round(float(s), 4)}
                for d, s in hits]
    retrieval["stats"] = stats

    # 후보 모음: 두 설정의 상위 3개 구역 + 키워드 검색 + 구역 단위 임베딩 검색
    bm = BM25([f"{s['title']}\n{s['text']}" for s in sections])
    svecs = emb.embed_documents([f"{s['title']}\n{s['text'][:SECTION_EMBED_CHARS]}" for s in sections])
    candidates = []
    for key, qv, qtext in zip(keys, qvecs, queries):
        kid = f"{key['qid']}:{key['k']}"
        pool = []
        for name in CONFIGS:
            pool += [sid for h in retrieval["keys"][kid][name] for sid in h["sections"]]
        ranked_bm = [sections[i]["id"] for i in bm.top(qtext, 20)]
        pool += ranked_bm[:3]
        sims = sorted(range(len(sections)), key=lambda i: -sum(a * b for a, b in zip(qv, svecs[i])))
        pool += [sections[i]["id"] for i in sims[:2]]
        uniq = list(dict.fromkeys(pool))
        for sid in ranked_bm[3:]:
            if len(uniq) >= MIN_CANDIDATES:
                break
            if sid not in uniq:
                uniq.append(sid)
        candidates.append({**key, "id": kid, "candidates": [
            {"section": sid, "title": by_id[sid]["title"], "source": by_id[sid]["source"],
             "text": by_id[sid]["text"]} for sid in shuffled(uniq, kid)]})

    with open(os.path.join(DATA, "retrieval.json"), "w", encoding="utf-8") as f:
        json.dump(retrieval, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DATA, "candidates.json"), "w", encoding="utf-8") as f:
        json.dump({"keys": candidates}, f, ensure_ascii=False, indent=1)
    n = [len(c["candidates"]) for c in candidates]
    print(f"후보: 핵심당 {min(n)}~{max(n)}개, 합계 {sum(n)}개")


if __name__ == "__main__":
    main()
