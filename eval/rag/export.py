"""CS 기본 질문의 모든 핵심에 대해 고른 설정(B, 800자)의 상위 3개 청크를 질문별 색인으로 만든다.

    .venv-eval/bin/python -m eval.rag.export

유료 API는 부르지 않는다. store_B.json 의 임베딩을 다시 쓴다.
결과: eval/rag_data/explain_index.json (원문 발췌가 들어 있어 git 제외, Lambda 패키지에도 들어가지 않음)
이 파일을 scripts/load_explain_index.py 가 DynamoDB에 새 항목으로 넣는다. MIT 고지 전문도 함께 넣는다.
"""
import json
import os
import urllib.parse

from core.explain import INDEX_VERSION
from eval.rag.build import CONFIGS, DATA, MODEL, ROOT, TOP_K, make_chunks, query_text
from eval.rag.corpus import SOURCES

CONFIG = "B"


def licenses(src_root: str) -> dict:
    out = {}
    for name, m in SOURCES.items():
        with open(os.path.join(src_root, m["dir"], "LICENSE"), encoding="utf-8") as f:
            text = f.read()
        out[name] = {"name": "MIT License", "copyright": m["license"].split(", ", 1)[1], "repo": m["repo"],
                     "url": f"{m['repo']}/blob/{m['commit']}/LICENSE", "text": text}
    return out


def build_index(sections, docs, keys, tops, lic) -> dict:
    """tops: 핵심마다 상위 청크 번호 목록. 질문마다 쓰인 청크·구역·저작권 표시만 담는다"""
    by_id = {s["id"]: s for s in sections}
    entries = {}
    for key, top in zip(keys, tops):
        e = entries.setdefault(str(key["qid"]), {"qid": key["qid"], "keys": [], "chunks": {}, "sections": {},
                                                 "licenses": {}})
        assert len(e["keys"]) == key["k"], "핵심 순서"
        e["keys"].append({"text": key["key"], "chunks": [str(n) for n in top]})
        for n in top:
            e["chunks"][str(n)] = [{"section": sid, "text": t} for sid, t in docs[n].metadata["parts"]]
            for sid, _ in docs[n].metadata["parts"]:
                s = by_id[sid]
                m = SOURCES[s["source"]]
                e["sections"][sid] = {"title": s["title"], "source": s["source"],
                                      "url": f"{m['repo']}/blob/{m['commit']}/{urllib.parse.quote(s['file'])}"}
                e["licenses"][s["source"]] = {f: lic[s["source"]][f] for f in ("name", "copyright", "url")}
    return {"version": INDEX_VERSION, "model": MODEL, "config": {**CONFIGS[CONFIG], "top_k": TOP_K},
            "licenses": lic, "entries": entries}


def main():
    import numpy as np
    import torch
    from langchain_huggingface import HuggingFaceEmbeddings

    with open(os.path.join(DATA, "sections.json"), encoding="utf-8") as f:
        sections = json.load(f)
    with open(os.path.join(DATA, f"store_{CONFIG}.json"), encoding="utf-8") as f:
        store = list(json.load(f).values())
    docs = make_chunks(sections, CONFIGS[CONFIG]["size"], CONFIGS[CONFIG]["overlap"])
    if [d.page_content for d in docs] != [s["text"] for s in store]:
        raise SystemExit("청크가 저장된 임베딩과 달라요. eval.rag.build 를 다시 실행하세요.")
    with open(os.path.join(ROOT, "data", "cs_basic.json"), encoding="utf-8") as f:
        keys = [{"qid": q["id"], "k": k, "question": q["title"], "key": text}
                for q in json.load(f)["questions"] for k, text in enumerate(q["key"])]
    emb = HuggingFaceEmbeddings(model_name=MODEL,
                                model_kwargs={"device": "mps" if torch.backends.mps.is_available() else "cpu"},
                                encode_kwargs={"normalize_embeddings": True, "batch_size": 16})
    sims = np.array(emb.embed_documents([query_text(k) for k in keys])) @ np.array([s["vector"] for s in store]).T
    tops = [[int(n) for n in np.argsort(-row)[:TOP_K]] for row in sims]
    index = build_index(sections, docs, keys, tops, licenses(os.path.join(DATA, "src")))

    # 적중률을 잰 검색 결과와 같은 청크가 담겼는지 확인한다
    with open(os.path.join(DATA, "retrieval.json"), encoding="utf-8") as f:
        measured = json.load(f)["keys"]
    for kid, r in measured.items():
        qid, k = kid.split(":")
        got = [docs[int(n)].metadata["sections"] for n in index["entries"][qid]["keys"][int(k)]["chunks"]]
        if got != [h["sections"] for h in r[CONFIG]]:
            raise SystemExit(f"{kid}: 측정한 검색 결과와 색인이 다릅니다.")
    path = os.path.join(DATA, "explain_index.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False)
    print(f"질문 {len(index['entries'])}개 · 핵심 {len(keys)}개 · "
          f"{os.path.getsize(path) / 1e6:.2f}MB · 측정한 핵심 {len(measured)}개와 검색 결과 일치")


if __name__ == "__main__":
    main()
