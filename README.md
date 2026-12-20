# TeachBank RAG Chatbot

> A bilingual virtual assistant for answering questions from banking documents, built with Retrieval-Augmented Generation (RAG).

The chatbot retrieves information from the TeachBank knowledge base before answering. When the documents do not provide relevant information, it is instructed to state that limitation instead of guessing. TeachBank and the accompanying documents are fictional materials created for an academic project.

See [chatbot scope and sample knowledge base](docs/SCOPE_KNOWLEDGE_BASE.md) for topic coverage, limitations, sources and representative questions.

<p align="center">
  <img src="docs/images/man-hinh-chao.jpg" alt="TeachBank chatbot welcome screen" width="48%" />
  <img src="docs/images/dang-chat.jpg" alt="TeachBank chatbot conversation screen" width="48%" />
</p>

## Features

- Ingests PDF, DOCX, and TXT files, normalizes Vietnamese text, and splits content by document sections.
- Performs hybrid search with dense embeddings and BM25 on Qdrant.
- Reranks retrieved passages with a multilingual cross-encoder running locally.
- Rewrites follow-up questions using the current conversation history.
- Streams answers in Vietnamese or English through a Streamlit interface.
- Writes local logs with selected sources, latency, token usage, and estimated cost.
- Includes unit tests, a RAGAS question set, and safety evaluation cases.

## Tech stack

| Component | Technology |
|---|---|
| UI | Streamlit |
| LLM and embeddings | OpenAI (`gpt-4o-mini`, `text-embedding-3-small`) |
| RAG framework | LangChain |
| Vector database | Qdrant with dense and sparse BM25 search |
| Reranker | `bge-reranker-v2-m3` via FastEmbed / ONNX |
| Packaging | Docker Compose |
| Testing and evaluation | pytest, RAGAS |

## Architecture

```text
PDF / DOCX / TXT
      │
      ▼
Load → normalize → chunk by section → dense embeddings + BM25 → Qdrant

Question + conversation history
      │
      ▼
Rewrite question → hybrid retrieval → rerank → context → OpenAI
                                                        │
                                                        ▼
                                                Streamlit (streaming)
```

## Quick start

### Requirements

- Docker Desktop and Docker Compose
- An OpenAI API key
- About 2 GB of RAM or more; the reranker and BM25 models are downloaded on first use

### Start on Windows PowerShell

```powershell
Copy-Item .env.example .env
notepad .env
```

Set `OPENAI_API_KEY` in `.env`, save the file, and run:

```powershell
docker compose up -d --build
docker compose run --rm app python -m app.ingest --path data/
```

Open [http://localhost:8501](http://localhost:8501). On macOS/Linux, use `cp .env.example .env` instead of `Copy-Item`.

### Demo questions

- “What is the annual fee for the primary and supplementary Visa Classic cards?”
- “What do I need to open an account online, and what transaction limit applies?”
- “Does TeachBank have a branch in Paris? Give me its address.”

OpenAI API calls may incur charges. Do not put API keys, customer data, or confidential information in the repository or demo.

## Evaluation

```powershell
# Unit tests use mock LLMs and embeddings; they do not call OpenAI
python -m pytest -q

# Validate the safety case format without calling OpenAI
python -m eval.run_safety --dry-run
```

RAGAS evaluation and a full safety run require Qdrant to be populated and a valid API key; they may incur API charges. See the [evaluation matrix](eval/TEST_MATRIX.md) for the current evidence and its limitations. The recorded safety result is from one preliminary run reviewed by one person; it is not a safety certification or a production-readiness claim.

## Repository structure

```text
app/                  chatbot UI and RAG pipeline
data/ngan_hang/       22 sample documents for the demo
docs/                 guides, screenshots, and presentation materials
eval/                 datasets, evaluation scripts, and evaluation matrix
tests/                unit tests and fixtures
tools/bank_docs/      Markdown sources and sample-document generator
Dockerfile            application image
docker-compose.yml    application + Qdrant
```

## Project documents

- [Lecturer guide and demo instructions](docs/GUIDE_FOR_LECTURER_VI.md)
- [Presentation slides](docs/slides/TeachBank_RAG_Chatbot.pptx) · [Presentation script](docs/presentation-script-vi.md)
- [Evaluation and safety test matrix](eval/TEST_MATRIX.md)
- [Planned issue roadmap](docs/ROADMAP_ISSUES.md)

## Limitations

- TeachBank and the sample documents are fictional and do not represent a real bank.
- Scanned PDFs are not supported by OCR.
- The chatbot does not authenticate users, access accounts, or perform transactions.
- Conversation history exists only in the current Streamlit session.

## License

No license has been specified. Choose a license before allowing others to reuse or redistribute this code.
