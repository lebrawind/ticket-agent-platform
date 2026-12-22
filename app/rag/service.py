from __future__ import annotations

import re
import time

from app.rag.embeddings import Embedder, HashingEmbedder
from app.rag.retriever import HybridRetriever, SearchHit

CITATION = re.compile(r"\[(\d+)\]")


class RagService:
    def __init__(
        self,
        embedder: Embedder | None = None,
        retriever: HybridRetriever | None = None,
        top_k: int = 4,
        min_sim: float = 0.1,
        chat_model=None,
    ):
        self.embedder = embedder or HashingEmbedder()
        self.retriever = retriever or HybridRetriever(embedder=self.embedder)
        self.top_k = top_k
        self.min_sim = min_sim
        self.chat_model = chat_model

    def search(self, query: str, top_k: int | None = None) -> list[SearchHit]:
        return self.retriever.search(query, top_k or self.top_k)

    def ask(self, question: str, top_k: int | None = None) -> dict:
        started = time.perf_counter()
        hits = self.search(question, top_k)
        retrieval_ms = int((time.perf_counter() - started) * 1000)
        if not hits:
            return self._insufficient(question, retrieval_ms, "无检索结果")

        top = hits[0]
        sufficient = top.vector_score >= self.min_sim or top.keyword_score >= 0.2
        if not sufficient:
            return self._insufficient(
                question,
                retrieval_ms,
                f"证据不足（Top1 相似度 {top.vector_score:.2f} < {self.min_sim}）",
                top.vector_score,
                top.keyword_score,
            )

        sources = [{"doc_id": h.doc.id, "title": h.doc.title} for h in hits]
        context = "\n\n".join(
            f"[{i + 1}] {h.doc.title}\n{h.doc.content}" for i, h in enumerate(hits)
        )
        answer = None
        llm_ms = 0
        if self.chat_model is not None:
            t0 = time.perf_counter()
            try:
                ai = self.chat_model.invoke(f"根据以下资料回答问题，引用时用 [编号]。\n{context}\n问题：{question}")
                answer = getattr(ai, "content", str(ai))
                llm_ms = int((time.perf_counter() - t0) * 1000)
            except Exception as exc:
                return {
                    "question": question,
                    "answer": "（AI 暂不可用，以下为相关规则原文）\n" + "\n".join(
                        f"【{h.doc.title}】{h.doc.content[:200]}" for h in hits
                    ),
                    "sources": sources,
                    "degraded": True,
                    "degradation_reason": f"LLM 调用失败: {exc}",
                    "retrieval_ms": retrieval_ms,
                    "llm_ms": int((time.perf_counter() - t0) * 1000),
                    "evidence": {"top1_vector_sim": top.vector_score, "sufficient": True},
                    "citations": [],
                    "invalid_citations": [],
                    "citation_valid": False,
                }
        if answer is None:
            answer = f"根据规则：{top.doc.content} [1]"

        citations, invalid = self.verify_citations(answer, len(sources))
        return {
            "question": question,
            "answer": answer,
            "sources": sources,
            "degraded": False,
            "degradation_reason": "",
            "retrieval_ms": retrieval_ms,
            "llm_ms": llm_ms,
            "evidence": {"top1_vector_sim": top.vector_score, "sufficient": True},
            "citations": citations,
            "invalid_citations": invalid,
            "citation_valid": bool(citations) and not invalid,
        }

    def _insufficient(
        self,
        question: str,
        retrieval_ms: int,
        reason: str,
        top1_sim: float = 0.0,
        top1_keyword: float = 0.0,
    ) -> dict:
        return {
            "question": question,
            "answer": "未找到相关信息，请换个说法或联系人工客服。",
            "sources": [],
            "degraded": True,
            "degradation_reason": reason,
            "retrieval_ms": retrieval_ms,
            "llm_ms": 0,
            "evidence": {
                "top1_vector_sim": top1_sim,
                "top1_keyword_score": top1_keyword,
                "sufficient": False,
            },
            "citations": [],
            "invalid_citations": [],
            "citation_valid": False,
        }

    @staticmethod
    def verify_citations(answer: str, source_count: int) -> tuple[list[int], list[int]]:
        citations: list[int] = []
        invalid: list[int] = []
        for match in CITATION.finditer(answer or ""):
            n = int(match.group(1))
            if 1 <= n <= source_count:
                citations.append(n)
            else:
                invalid.append(n)
        return list(dict.fromkeys(citations)), list(dict.fromkeys(invalid))
