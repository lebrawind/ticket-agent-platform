"""Retrieval eval for the policy knowledge base (12 rule documents).

    python eval/run_rag.py     # offline, deterministic; writes eval/rag_report.md

Question types:
  TERM / MIXED   wording close to the rule text
  PARAPHRASE     how a customer would actually say it, little word overlap with the rule
  NEGATIVE       not answerable from the knowledge base; the evidence gate should refuse
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings
from app.rag.service import RagService


def main() -> None:
    cases = json.loads((ROOT / "eval" / "rag_cases.json").read_text(encoding="utf-8"))
    rag = RagService()
    rows = []
    for case in cases:
        expected = set(case["expected_any"])
        if not expected:
            refused = rag.ask(case["query"])["degraded"]
            rows.append({**case, "ok": refused, "rank": 0, "result": "拦截" if refused else "漏过"})
            continue
        rank = next(
            (i for i, hit in enumerate(rag.search(case["query"], top_k=5), start=1) if hit.doc.id in expected), 0
        )
        rows.append({**case, "ok": rank > 0, "rank": rank, "result": f"rank={rank}" if rank else "MISS"})

    def stats(kinds: set[str]) -> tuple[int, int, float]:
        sub = [r for r in rows if r["qtype"] in kinds]
        hits = sum(r["ok"] for r in sub)
        mrr = sum(1 / r["rank"] for r in sub if r["rank"]) / len(sub) if sub else 0.0
        return hits, len(sub), mrr

    close = stats({"TERM", "MIXED"})
    para = stats({"PARAPHRASE"})
    positive = stats({"TERM", "MIXED", "PARAPHRASE"})
    negative = stats({"NEGATIVE"})

    embedder = "HashingEmbedder（字和二字词的哈希词袋，不是语义向量）" if settings.embedding_provider == "hash" \
        else settings.embedding_provider
    report = [
        f"# 规则检索评测（{len(rows)} 题）",
        "",
        f"- 向量：{embedder}；关键词路为字/二字词重合；RRF 融合",
        f"- 知识库 12 条规则文档；题目里 {para[1]} 条是口语化改写，{negative[1]} 条是知识库答不了的",
        "",
        "| 题型 | HitRate@5 | MRR |",
        "|---|---|---|",
        f"| 贴近原文（TERM / MIXED） | {close[0]}/{close[1]} | {close[2]:.3f} |",
        f"| 口语改写（PARAPHRASE） | {para[0]}/{para[1]} | {para[2]:.3f} |",
        f"| 全部可答题 | {positive[0]}/{positive[1]} | {positive[2]:.3f} |",
        "",
        f"答不了的问题被证据门控拦下：**{negative[0]}/{negative[1]}**",
        "",
        "| # | 题型 | 问题 | 期望 | 结果 |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        report.append(f"| {r['id']} | {r['qtype']} | {r['query']} | {','.join(r['expected_any']) or '拒答'} | {r['result']} |")
    text = "\n".join(report) + "\n"
    (ROOT / "eval" / "rag_report.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
