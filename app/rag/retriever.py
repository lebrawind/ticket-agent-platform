from __future__ import annotations

import re
from dataclasses import dataclass

from app.rag.documents import Document, SEED_DOCUMENTS
from app.rag.embeddings import Embedder, HashingEmbedder, cosine


@dataclass
class SearchHit:
    doc: Document
    score: float
    vector_score: float
    keyword_score: float


def tokenize(text: str) -> set[str]:
    text = (text or "").lower()
    tokens: set[str] = set(re.findall(r"[a-z0-9]+", text))
    chinese_chars = re.findall(r"[\u4e00-\u9fff]", text)
    tokens.update(chinese_chars)
    for match in re.finditer(r"[\u4e00-\u9fff]+", text):
        segment = match.group()
        for i in range(len(segment) - 1):
            tokens.add(segment[i : i + 2])
    return tokens


class HybridRetriever:
    def __init__(self, documents: list[Document] | None = None, embedder: Embedder | None = None):
        self.documents = documents or SEED_DOCUMENTS
        self.embedder = embedder or HashingEmbedder()
        self._vectors = [self.embedder.embed(f"{d.title}\n{d.content}") for d in self.documents]
        self._tokens = [tokenize(f"{d.title} {d.content}") for d in self.documents]

    def search(self, query: str, top_k: int = 5) -> list[SearchHit]:
        if not query or not query.strip():
            return []
        query_vec = self.embedder.embed(query)
        query_tokens = tokenize(query)

        vector_scores = [cosine(query_vec, vec) for vec in self._vectors]
        keyword_scores = []
        for doc, doc_tokens in zip(self.documents, self._tokens):
            overlap = len(query_tokens & doc_tokens)
            title_tokens = tokenize(doc.title)
            title_overlap = len(query_tokens & title_tokens)
            denom = max(1, len(query_tokens))
            keyword_scores.append(overlap / denom + 0.5 * title_overlap / denom)

        vec_rank = {
            idx: rank
            for rank, idx in enumerate(
                sorted(range(len(self.documents)), key=lambda i: vector_scores[i], reverse=True), start=1
            )
        }
        kw_rank = {
            idx: rank
            for rank, idx in enumerate(
                sorted(
                    [i for i in range(len(self.documents)) if keyword_scores[i] > 0],
                    key=lambda i: keyword_scores[i],
                    reverse=True,
                ),
                start=1,
            )
        }

        fused: list[SearchHit] = []
        for idx, doc in enumerate(self.documents):
            score = 0.0
            if idx in vec_rank:
                score += 1.0 / (20 + vec_rank[idx])
            if idx in kw_rank:
                score += 2.0 / (20 + kw_rank[idx])
            fused.append(
                SearchHit(
                    doc=doc,
                    score=score,
                    vector_score=vector_scores[idx],
                    keyword_score=keyword_scores[idx],
                )
            )
        fused.sort(key=lambda hit: (hit.score, hit.vector_score, hit.keyword_score), reverse=True)
        return fused[:top_k]
