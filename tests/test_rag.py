from app.rag.service import RagService


def test_retrieval_hits_expected_document():
    rag = RagService()

    hits = rag.search("退票手续费怎么算", top_k=3)

    assert hits
    assert hits[0].doc.id == "R001"
    assert hits[0].keyword_score > 0


def test_ask_answer_has_valid_citation():
    rag = RagService()

    result = rag.ask("儿童票多少钱")

    assert result["degraded"] is False
    assert result["sources"][0]["doc_id"] == "R005"
    assert result["citation_valid"] is True
    assert result["citations"]


def test_negative_question_is_gated():
    rag = RagService()

    result = rag.ask("今天天气怎么样")

    assert result["degraded"] is True
    assert result["sources"] == []
    assert "证据不足" in result["degradation_reason"]


def test_verify_citations_detects_out_of_range():
    citations, invalid = RagService.verify_citations("规则 A [1]，规则 B [3]", 2)

    assert citations == [1]
    assert invalid == [3]
