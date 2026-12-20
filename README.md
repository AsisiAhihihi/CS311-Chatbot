# TeachBank RAG Chatbot

> A bilingual virtual assistant for answering questions from banking documents, built with Retrieval-Augmented Generation (RAG).

The chatbot retrieves information from the TeachBank knowledge base before answering. When the documents do not provide relevant information, it is instructed to state that limitation instead of guessing. TeachBank and the accompanying documents are fictional materials created for an academic project.

See [chatbot scope and sample knowledge base](docs/SCOPE_KNOWLEDGE_BASE.md) for topic coverage, limitations, sources and representative questions.

<p align="center">
  <img src="docs/images/teachbank-welcome.png" alt="TeachBank welcome screen with six suggested questions" width="48%" />
  <img src="docs/images/teachbank-sources.png" alt="Sample response with the source file and effective date expanded" width="48%" />
</p>

The screenshots show the Streamlit UI with a simulated reply. See the [mobile view](docs/images/teachbank-mobile.png) and the [demo guide](docs/GUIDE_FOR_LECTURER_VI.md) for clips from an earlier live run.

## Features

- Ingests PDF, DOCX, and TXT files, normalizes Vietnamese text, and splits content by document sections.
- Performs hybrid search with dense embeddings and BM25 on Qdrant.
- Reranks retrieved passages with a multilingual cross-encoder running locally.
- Rewrites follow-up questions using the current conversation history.
- Streams answers in Vietnamese or English through a Streamlit interface.
- Displays retrieved sources, page numbers and effective dates when available. Local logs include retrieval scores, latency, token usage and estimated chat cost. Raw questions and rewritten queries stay out of the turn log.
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
- Allow at least 2 GB of RAM for the services and several GB of free disk space for the Docker build and model cache. The first run needs internet access for BM25 and the local reranker. Set `RERANK_ENABLED=false` to reduce memory use.
- OpenAI charges may apply for indexing, chat and live evaluations. Use only the synthetic documents provided for this demo.

### Start on Windows PowerShell

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Set `OPENAI_API_KEY` in `.env`, save the file, and run:

```powershell
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
docker compose run --rm app python -m app.ingest --path data/
```

Open [http://localhost:8501](http://localhost:8501). On macOS/Linux, create the file with `cp -n .env.example .env` and edit it with your preferred editor. A healthy container means the service is reachable. Check the ingestion summary for zero failed files, then use **Kiểm tra lại** in the UI if it was open during indexing.

### Running and stopping the services

```powershell
docker compose logs --tail 100 app qdrant
docker compose logs -f app
# Press Ctrl+C to exit the log viewer
docker compose down
```

Compose exposes the app and Qdrant only on this machine. If a port is busy, set `APP_PORT` or `QDRANT_PORT` in `.env` and use the new port on the host. Inside Compose, the app connects to `http://qdrant:6333`. The default health endpoints are [Streamlit](http://localhost:8501/_stcore/health) and [Qdrant](http://localhost:6333/readyz).

The app reads `data/` through a read-only mount. Compose preserves `qdrant_storage/`, `logs/`, `eval/results/` and the named `model_cache` volume across normal restarts. Rebuild with `docker compose up -d --build --wait` after changing code. To run the offline suite in the built image use `docker compose run --rm --no-deps app python -m pytest -q`.

### Docker Desktop without shared folders

Use this alternative when Docker Desktop cannot mount the project directory. It stores documents, logs, evaluation results and the index in separate Docker volumes. The following PowerShell commands use the same `.env` and ports as above. Run one mode at a time.

```powershell
$demo = @('-p','teachbank-demo','-f','docker-compose.yml','-f','docker-compose.demo.yml')
docker compose @demo up -d --build --wait
docker compose @demo cp ./data/ngan_hang app:/app/data/
docker compose @demo exec app python -m app.ingest --path data/
docker compose @demo logs --tail 50 app
# After the demo
docker compose @demo down
```

Repeat the copy and ingestion steps after editing the sample documents. Run `docker compose @demo exec app python -m pytest -q` to check the copied samples without calling OpenAI.

### Demo questions

- “What is the annual fee for the primary and supplementary Visa Classic cards?”
- “What do I need to open an account online, and what transaction limit applies?”
- “Does TeachBank have a branch in Paris? Give me its address.”

OpenAI API calls may incur charges. Do not put API keys, customer data, or confidential information in the repository or demo.

### Repeat ingestion and migration

**Use separate Qdrant collections for independent datasets.** File and directory IDs depend only on normalized absolute paths. They cannot distinguish hosts, containers, or different volumes mounted at the same path. Two deployments using `/app/data` in a shared collection could overwrite or prune each other's points. Keep mount paths stable within each dataset. Ingestion keeps the original relative `source` for citations, so distinct paths can share a display name.

By default, ingestion keeps deleted files in the index. `--prune` removes missing files only within a successfully scanned and ingested directory. A single-file run never prunes. An unreadable directory aborts the scan before any writes.

Ingestion rejects a requested file or directory before accessing the collection if that path or any parent is a symlink, Windows junction or other reparse point. When scanning a directory, it skips links inside the tree and protects their original paths and descendants from pruning even if a link now points elsewhere.

For new or changed files, ingestion checks the bytes it parses against the initial file hash. A mismatch or invalid UTF-8 in a TXT file fails that file and preserves the previous points. Only explicit dates in the opening lines or the recognized document footer supply document-wide effective dates. Dates inside sections stay in the section text.

Older points with only a relative source have no verifiable root. Ingestion leaves them untouched and reports a matching path as failed, even if the content hashes agree. It checks possible relative names from parent directories, so an unrelated legacy name can also block a file. To migrate, index the authoritative source trees into a **separate empty collection**, verify the results, then switch readers. Keep the original collection for rollback. `--recreate` deletes the entire selected collection.

Run one ingestion writer per collection. Replacement writes new chunks before deleting the old points. Readers can briefly see both versions or a partial batch. On a write error, ingestion attempts to remove only newly written points. An interruption or failed cleanup can leave mixed or incomplete versions visible until the next successful run over the same files.

## Evaluation

```powershell
# In a Python virtual environment
python -m pip install -r requirements.txt -r requirements-dev.txt
# Unit tests and dataset checks do not call OpenAI
python -m pytest -q
python -m eval.run_ragas --dry-run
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
- [Issue roadmap and GitHub links](docs/ROADMAP_ISSUES.md)
- [Eight short demo clips](docs/slides/video/) embedded in the slides

The full source recording uses Git LFS. If your checkout contains only a pointer, run `git lfs install --local` and `git lfs pull`. The app, short clips and slides work without the full recording.

## Limitations

- TeachBank and the sample documents are fictional and do not represent a real bank.
- Scanned PDFs are not supported by OCR.
- The chatbot does not authenticate users, access accounts, or perform transactions.
- Conversation history exists only in the current Streamlit session.
- Retrieval can miss a relevant passage. The source panel lists the retrieved documents and does not verify individual claims. The assistant uses a local fallback when no passages survive filtering.

## License

No license has been specified. Choose a license before allowing others to reuse or redistribute this code.
