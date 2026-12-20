"""Only explicitly reviewed local files are indexed."""

import hashlib
import json
import logging
import math
import os
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "knowledge_base"
APPROVED = ("guide.json",)
GUIDE_SHA256 = "5129b7acf1d395a05f6b12dd23c1cf155c47f00d89e1112f345ae1d8156f22a7"


def tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - set(
        [
            "my",
            "in",
            "is",
            "a",
            "of",
            "the",
            "for",
            "on",
            "does",
            "explain",
            "what",
            "and",
            "how",
            "to",
            "or",
            "this",
            "an",
            "show",
            "me",
        ]
    )


def chunks(path, size, overlap):
    if not 0 <= overlap < size <= 4000 or size < 80:
        raise ValueError("Invalid chunk settings")
    if path.is_symlink() or path.stat().st_size > 500000:
        raise ValueError("Invalid document")
    raw = path.read_text(encoding="utf8")
    if (
        path == ROOT / "guide.json"
        and hashlib.sha256(raw.encode()).hexdigest() != GUIDE_SHA256
    ):
        raise ValueError("Guide requires review")
    if path.suffix == ".json":
        rows = json.loads(raw)
    elif path.suffix in (".md", ".txt"):
        rows = [dict(title=path.stem, source=path.name, text=raw)]
    else:
        raise ValueError("Unsupported format")
    for row in rows:
        body = " ".join(row["text"].split())
        for start in range(0, len(body), size - overlap):
            yield {
                k: row[k]
                for k in ("title", "source", "author", "url", "page")
                if k in row
            } | {"text": body[start : start + size]}
            if start + size >= len(body):
                break


@lru_cache
def index():
    docs = {}
    for name in APPROVED:
        for doc in chunks(
            ROOT / name,
            int(os.getenv("VANGUARD_RAG_CHUNK_SIZE", 500)),
            int(os.getenv("VANGUARD_RAG_CHUNK_OVERLAP", 100)),
        ):
            docs.setdefault(doc["text"].casefold(), doc)
    return list(docs.values())


def retrieve(question):
    query = tokens(question)
    found = []
    for doc in index():
        title = tokens(doc["title"])
        words = title | tokens(doc["text"])
        score = sum(3 if t in title else 1 for t in query & words) / math.sqrt(
            max(1, len(query) * (len(words) + 8 * len(title)))
        )
        if score and score >= float(os.getenv("VANGUARD_RAG_MIN_SCORE", 0.18)):
            found.append(dict(doc, score=round(score, 5)))
    logging.getLogger(__name__).info("matching chunks=%d", len(found))
    return sorted(found, key=lambda d: -d["score"])[
        : max(1, min(10, int(os.getenv("VANGUARD_RAG_TOP_K", 5))))
    ]
