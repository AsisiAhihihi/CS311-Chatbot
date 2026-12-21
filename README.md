# TeachBank RAG Chatbot Architecture

TeachBank RAG Chatbot is a document-grounded assistant for a fictional bank. It uses Retrieval-Augmented Generation (RAG) to find relevant passages before generating an answer. The TeachBank documents and figures are sample data for an academic project.

## Overview

```mermaid
flowchart LR
    subgraph INGEST[Document processing]
        A[PDF, DOCX, TXT] --> B[Load and normalize]
        B --> C[Split by section]
        C --> D[Dense embeddings and BM25]
        D --> E[(Qdrant)]
    end
    subgraph CHAT[Question answering]
        F[Question and conversation history] --> G[Rewrite follow-up question]
        G --> H[Hybrid retrieval]
        E --> H
        H --> I[Rerank passages]
        I --> J[Build context]
        J --> K[Language model]
        K --> L[Answer]
    end
```

## Document processing

1. **Load documents**  `app/loaders.py` extracts text from PDF, DOCX, and TXT files, normalizes it, and preserves source information.
2. **Split content**  `app/ingest.py` splits documents into passages and attaches metadata such as the source file, page, and effective date when available.
3. **Index passages**  `app/vectorstore.py` creates dense embeddings and BM25 sparse representations, then stores the passages in Qdrant. Ingestion can be repeated when documents change.

The sample documents are in [`data/ngan_hang/`](data/ngan_hang/). Their editable source content and generator are in [`tools/bank_docs/`](tools/bank_docs/).

## Question answering

1. **Handle conversation context**  `app/chain.py` accepts a question and conversation history. It rewrites follow-up questions into clearer retrieval queries when needed.
2. **Retrieve passages**  `app/retriever.py` combines semantic and keyword search in Qdrant.
3. **Select context**  `app/reranker.py` can use a cross-encoder to rerank and filter retrieved passages.
4. **Generate an answer**  `app/chain.py` sends the selected passages through the prompt in `app/prompts.py` to a language model. It supports streaming responses and returns a message about missing information when no passages are selected.
5. **Connect the interface**  `app/ui.py` is the Streamlit entry point. Each turn's trace records sources, latency, and token usage for the interface or evaluation tools.

## Main components

| Component | Technology or source file |
| --- | --- |
| Interface | Streamlit, `app/ui.py` |
| Conversation pipeline | LangChain, `app/chain.py` |
| Answer model and dense embeddings | OpenAI, configured in `app/config.py` |
| Hybrid search and storage | Qdrant, `app/retriever.py`, `app/vectorstore.py` |
| Reranking | FastEmbed and a cross-encoder, `app/reranker.py` |
| Document ingestion | `app/loaders.py`, `app/ingest.py` |
| Tests | `tests/` |
| Packaging | `docker/Dockerfile`, `docker/compose.yml` |

See [`docs/SCOPE_KNOWLEDGE_BASE.md`](docs/SCOPE_KNOWLEDGE_BASE.md) for the chatbot's scope and sample knowledge base.
