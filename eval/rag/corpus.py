"""해설 근거 자료(MIT 라이선스 저장소)를 제목 단위 구역(section)으로 나눈다.

구역은 정답 표시의 단위다. 청크 크기가 달라도 같은 구역 표시로 채점할 수 있도록
청크는 반드시 한 구역 안에서만 만든다. 이 파일은 표준 라이브러리만 쓴다.
"""
import hashlib
import os
import re

# 쓰는 자료: MIT 라이선스만. 매일메일(라이선스 없음)은 쓰지 않는다.
SOURCES = {
    "gyoogle": {
        "dir": "tech-interview-for-developer",
        "repo": "https://github.com/gyoogle/tech-interview-for-developer",
        "commit": "41a7e91356adae7ee598d5ee3c27438449ce55d8",
        "license": "MIT, Copyright (c) 2019 Gyuseok Kim",
    },
    "jbee": {
        "dir": "Interview_Question_for_Beginner",
        "repo": "https://github.com/jbee37142/Interview_Question_for_Beginner",
        "commit": "26c959a31f279295931130833cb6d0a43592e26e",
        "license": "MIT, Copyright (c) 2017 Jbee",
    },
}

MIN_SECTION_CHARS = 40
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def clean_inline(text: str) -> str:
    """HTML 태그·이미지·링크 주소·강조 기호를 걷어 낸 한 줄 텍스트."""
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<img[^>]*>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(^|\s)#{1,6}(?=\s)", " ", text)  # 목록 안의 제목 기호
    text = re.sub(r"[*_`]{1,3}", "", text)
    return " ".join(text.split())


def _clean_heading(h: str) -> str:
    return clean_inline(h).strip(" .:") or "(제목 없음)"


def split_sections(markdown: str):
    """마크다운을 [(제목 경로 리스트, 본문)] 으로. 코드 블록은 뺀다."""
    markdown = re.sub(r"```.*?```", "\n", markdown, flags=re.S)
    path, out, buf = [], [], []

    def flush():
        lines = [re.sub(r"^\s*>\s?", "", l) for l in buf]  # 인용 기호
        body = "\n".join(lines)
        paras = [clean_inline(p) for p in re.split(r"\n\s*\n", body)]
        text = "\n\n".join(p for p in paras if p and not re.fullmatch(r"[-|:\s]+", p))
        if len(text) >= MIN_SECTION_CHARS:
            out.append((list(path), text))
        buf.clear()

    for line in markdown.splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            del path[level - 1:]
            while len(path) < level - 1:
                path.append("")
            path.append(_clean_heading(m.group(2)))
        else:
            buf.append(line)
    flush()
    return [([p for p in hp if p], t) for hp, t in out]


def section_id(source: str, rel: str, n: int) -> str:
    return hashlib.sha1(f"{source}:{rel}:{n}".encode()).hexdigest()[:10]


def _skip(source: str, root: str, dirpath: str, name: str) -> bool:
    if not name.endswith(".md") or name.endswith(".en.md"):
        return True
    if dirpath == root:  # 맨 위 README는 목차
        return True
    if name.lower().startswith("toc"):
        return True
    return False


def load_sections(src_root: str):
    """자료 폴더 전체를 구역 목록으로. 각 구역은 dict."""
    sections = []
    for source, meta in SOURCES.items():
        root = os.path.join(src_root, meta["dir"])
        for dirpath, dirnames, files in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for name in sorted(files):
                if _skip(source, root, dirpath, name):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root)
                with open(full, encoding="utf-8", errors="replace") as f:
                    md = f.read()
                title = os.path.splitext(name)[0]
                for n, (hpath, text) in enumerate(split_sections(md)):
                    sections.append({
                        "id": section_id(source, rel, n),
                        "source": source,
                        "file": rel,
                        "path": hpath,
                        "title": " › ".join([title] + hpath) if hpath else title,
                        "url": f"{meta['repo']}/blob/{meta['commit']}/{rel}",
                        "text": text,
                    })
    return sections
