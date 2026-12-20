import pytest
from qdrant_client import models

from app.ingest import ingest
from app.retriever import HybridRetriever
from app.vectorstore import count_chunks, ensure_collection, make_vectorstore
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
    assert len(HybridRetriever(store, settings).search("nghỉ phép", k=1)) == 1


def test_empty_collection_and_empty_query(settings, client, embeddings, sparse, monkeypatch):
    assert count_chunks(client, settings.qdrant_collection) == 0
    ensure_collection(client, settings, embeddings)
    store = make_vectorstore(client, settings, embeddings, sparse)
    retriever = HybridRetriever(store, settings)
    assert retriever.search("phí thẻ") == []
    monkeypatch.setattr(store, "similarity_search_with_score", lambda *a, **kw: pytest.fail())
    assert retriever.search("   ") == []
    assert retriever.search("phí thẻ", k=0) == []


def test_known_dimension_needs_no_api_probe(settings, client, embeddings, sparse, monkeypatch):
    settings.openai_embedding_model = "text-embedding-3-small"
    for method in ("embed_documents", "embed_query"):
        monkeypatch.setattr(type(embeddings), method, lambda *a, **kw: pytest.fail())
    ensure_collection(client, settings, embeddings)
    make_vectorstore(client, settings, embeddings, sparse)
    settings.openai_embedding_model = "text-embedding-3-large"
    with pytest.raises(ValueError, match="Collection"):
        make_vectorstore(client, settings, embeddings, sparse)


def test_reject_sparse_without_idf(settings, client, embeddings, sparse):
    client.create_collection(
        settings.qdrant_collection,
        vectors_config={"dense": models.VectorParams(size=32, distance=models.Distance.COSINE)},
        sparse_vectors_config={"sparse": models.SparseVectorParams()},
    )
    with pytest.raises(ValueError, match="BM25/IDF"):
        make_vectorstore(client, settings, embeddings, sparse)
    assert client.collection_exists(settings.qdrant_collection)
