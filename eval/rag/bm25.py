"""정답 후보 모음용 키워드 검색(BM25). 임베딩과 다른 방식의 후보를 섞어
후보 목록이 비교 대상(임베딩 검색) 쪽으로만 치우치지 않게 한다. 표준 라이브러리만 쓴다.
"""
import math
import re
from collections import Counter

_WORD = re.compile(r"[a-z0-9_+#.]+|[가-힣]+")


def tokens(text: str):
    """영문·숫자는 단어, 한글은 글자 두 개씩(조사가 붙어도 맞도록)."""
    out = []
    for w in _WORD.findall(text.lower()):
        if w[0] >= "가":
            out.extend(w[i:i + 2] for i in range(max(1, len(w) - 1)))
        else:
            w = w.strip(".")
            if w:
                out.append(w)
    return out


class BM25:
    def __init__(self, docs, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(tokens(d)) for d in docs]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / max(1, len(self.len))
        df = Counter(w for t in self.tf for w in t)
        n = len(docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}

    def scores(self, query: str):
        q = Counter(tokens(query))
        out = []
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for w in q:
                f = tf.get(w)
                if f:
                    s += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / self.avg))
            out.append(s)
        return out

    def top(self, query: str, k: int):
        s = self.scores(query)
        return sorted(range(len(s)), key=lambda i: -s[i])[:k]
