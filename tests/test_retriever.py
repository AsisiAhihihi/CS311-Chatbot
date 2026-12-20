from app.ingest import ingest
from app.retriever import HybridRetriever
from app.vectorstore import make_vectorstore
from tests.conftest import FIXTURES


def test_hybrid_search_on_qdrant(tmp_path, settings, client, embeddings, sparse):
    data = tmp_path / "data"
    data.mkdir()
    (data / "nghi_phep.txt").write_text((FIXTURES / "quy_trinh_nghi_phep.txt").read_text("utf-8"), "utf-8")
    ingest(data, settings, client, embeddings, sparse)

    store = make_vectorstore(client, settings, embeddings, sparse)
    results = HybridRetriever(store, settings).search("12 ngày phép năm")
    assert results and len(results) <= settings.retrieval_top_k
    assert all(r.doc.metadata["source"] == "nghi_phep.txt" for r in results)
    # Dense trong test là embedding giả ngẫu nhiên nên chỉ đảm bảo chunk đúng có trong top-k
    # (nhờ BM25), không đảm bảo đứng đầu sau khi fusion.
    assert any("12 ngày phép năm" in r.doc.page_content for r in results)
    assert results == sorted(results, key=lambda r: r.hybrid_score, reverse=True)
