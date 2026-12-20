"""Kết nối Qdrant và tạo vector store hybrid (dense + sparse BM25)."""

from __future__ import annotations

import warnings

from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore, RetrievalMode
from langchain_qdrant.sparse_embeddings import SparseEmbeddings
from qdrant_client import QdrantClient, models

from app.config import Settings

DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "sparse"

KNOWN_EMBEDDING_DIMS = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
}


def make_client(settings: Settings, timeout: int = 30) -> QdrantClient:
    if settings.qdrant_url == ":memory:":
        return QdrantClient(location=":memory:")
    return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None, timeout=timeout)


def make_embeddings(settings: Settings) -> Embeddings:
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(
        model=settings.openai_embedding_model,
        api_key=settings.openai_api_key or None,
        max_retries=settings.openai_max_retries,
    )


def make_sparse_embeddings(settings: Settings) -> SparseEmbeddings:
    from langchain_qdrant import FastEmbedSparse

    return FastEmbedSparse(model_name=settings.sparse_model)


def embedding_dim(settings: Settings, embeddings: Embeddings) -> int:
    dim = KNOWN_EMBEDDING_DIMS.get(settings.openai_embedding_model)
    return dim if dim is not None else len(embeddings.embed_query("dimension probe"))


def ensure_collection(
    client: QdrantClient, settings: Settings, embeddings: Embeddings, recreate: bool = False
) -> None:
    """Tạo collection với 1 dense vector + 1 sparse vector (BM25 cần modifier IDF)."""
    name = settings.qdrant_collection
    exists = client.collection_exists(name)
    if exists and recreate:
        client.delete_collection(name)
        exists = False
    if exists:
        return
    client.create_collection(
        collection_name=name,
        vectors_config={
            DENSE_VECTOR_NAME: models.VectorParams(
                size=embedding_dim(settings, embeddings), distance=models.Distance.COSINE
            )
        },
        sparse_vectors_config={
            SPARSE_VECTOR_NAME: models.SparseVectorParams(modifier=models.Modifier.IDF)
        },
    )
    with warnings.catch_warnings():  # Qdrant local/in-memory không dùng payload index
        warnings.simplefilter("ignore", UserWarning)
        for field in ("metadata.source", "metadata.doc_id"):
            client.create_payload_index(name, field, models.PayloadSchemaType.KEYWORD)


def make_vectorstore(
    client: QdrantClient,
    settings: Settings,
    embeddings: Embeddings,
    sparse_embeddings: SparseEmbeddings,
) -> QdrantVectorStore:
    # LangChain mặc định gửi một đoạn thử tới API ngay cả khi đã biết số chiều.
    # Kiểm tra cả cấu hình IDF trước khi đọc hoặc ghi vào collection có sẵn.
    params = client.get_collection(settings.qdrant_collection).config.params
    dense = params.vectors.get(DENSE_VECTOR_NAME) if isinstance(params.vectors, dict) else None
    sparse = (params.sparse_vectors or {}).get(SPARSE_VECTOR_NAME)
    if (
        not dense or dense.distance != models.Distance.COSINE
        or dense.size != embedding_dim(settings, embeddings)
        or not sparse or sparse.modifier != models.Modifier.IDF
    ):
        raise ValueError(
            "Collection không khớp với dense cosine và sparse BM25/IDF. "
            "Kiểm tra model embedding hoặc nạp dữ liệu vào collection mới."
        )
    return QdrantVectorStore(
        client=client,
        collection_name=settings.qdrant_collection,
        embedding=embeddings,
        sparse_embedding=sparse_embeddings,
        retrieval_mode=RetrievalMode.HYBRID,
        vector_name=DENSE_VECTOR_NAME,
        sparse_vector_name=SPARSE_VECTOR_NAME,
        validate_collection_config=False,
    )


def count_chunks(client: QdrantClient, collection: str) -> int:
    if not client.collection_exists(collection):
        return 0
    return client.count(collection, exact=True).count
