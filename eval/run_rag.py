from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.rag.service import RagService  # noqa: E402


def main() -> None:
    cases = json.loads((ROOT / "eval" / "rag_cases.json").read_text(encoding="utf-8"))
    rag = RagService()
    hits = 0
    mrr_total = 0.0
    rows = []

    for case in cases:
        expected = set(case["expected_any"])
        results = rag.search(case["query"], top_k=5)
        if not expected:
            ok = rag.ask(case["query"])["degraded"]
            rows.append((case["id"], case["query"], "NEGATIVE", "拦截" if ok else "漏过"))
            if ok:
                hits += 1
            continue

        rank = 0
        for index, hit in enumerate(results, start=1):
            if hit.doc.id in expected:
                rank = index
                break
        ok = rank > 0
        if ok:
            hits += 1
            mrr_total += 1.0 / rank
        rows.append((case["id"], case["query"], ",".join(sorted(expected)),
                     f"rank={rank}" if ok else "MISS"))

    n = len(cases)
    positives = sum(1 for c in cases if c["expected_any"])
    print(f"HitRate@5: {hits}/{n} ({hits * 100 / n:.0f}%)  MRR: {mrr_total / positives:.3f}")
    for row in rows:
        print(f"#{row[0]:>2} | {row[2]:<10} | {row[3]:<8} | {row[1]}")

    report = [
        "# RAG starter evaluation（16 题，HitRate@5 / MRR）",
        "",
        f"- HitRate@5: **{hits}/{n}** ({hits * 100 / n:.0f}%)",
        f"- MRR: **{mrr_total / positives:.3f}**",
        "- Embedding: HashingEmbedder(1024) for offline tests; switch `EMBEDDING_PROVIDER=bge-m3` to evaluate BGE-M3.",
        "- 说明：当前为 starter 集（12 条规则文档/16 题），后续扩到 30–45 题 + holdout。",
        "",
        "| # | 问题 | 期望 | 结果 |",
        "|---|---|---|---|",
    ]
    for row in rows:
        report.append(f"| {row[0]} | {row[1]} | {row[2]} | {row[3]} |")
    (ROOT / "eval" / "rag_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
