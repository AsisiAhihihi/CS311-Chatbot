# TeachBank RAG Chatbot

The Python backend answers questions about a fictional bank using [22 sample documents](docs/SCOPE_KNOWLEDGE_BASE.md). It supports hybrid retrieval in Qdrant, local reranking and conversational RAG. The Streamlit page currently shows a placeholder. Chat is unavailable in the browser.

## Open work

| Issue | Starting point | What to deliver |
| --- | --- | --- |
| [#6 Streamlit chat](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/6) | [app/ui.py](app/ui.py) and [app/chain.py](app/chain.py) | Connect `build_pipeline(get_settings())` to the UI. Stream replies with `pipeline.stream(question, history)`, keep each session separate and test reset and error handling. |
| [#8 Evaluation](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/8) | [eval/](eval/) and [test fixtures](tests/conftest.py) | Build reference questions and safety cases, validate them offline and document the results of any live runs. Keep the backend tests passing. |
| [#10 Documentation and demo](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/10) | [docs/](docs/) and this README | Document the architecture and demo steps. Update screenshots, slides and recordings after the UI is ready. Use verified results from #8. |

Start #6 and #8 independently from `main`. Each pull request should include its issue number and the checks performed.

## Offline backend tests

Run these commands in a Python virtual environment. The tests use fake models and an in-memory database.

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```

## Run the backend

### Requirements

- Docker Desktop and Docker Compose
- An OpenAI API key for indexing or live queries
- Allow at least 2 GB of RAM for the services and several GB of free disk space for the Docker build and model cache. The first run needs internet access for BM25 and the local reranker. Set `RERANK_ENABLED=false` to reduce memory use.
- OpenAI charges may apply for indexing and live queries. Use only the synthetic documents provided for this demo.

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

The [Streamlit placeholder](http://localhost:8501) confirms the server is up. On macOS/Linux, create the file with `cp -n .env.example .env` and edit it with your preferred editor. A healthy container means the service is reachable. Check the ingestion summary for zero failed files.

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

Repeat the copy and ingestion steps after editing the sample documents. Run `docker compose @demo exec app python -m pytest -q` to run the offline backend tests.

### Repeat ingestion and migration

**Use separate Qdrant collections for independent datasets.** File and directory IDs depend only on normalized absolute paths. They cannot distinguish hosts, containers, or different volumes mounted at the same path. Two deployments using `/app/data` in a shared collection could overwrite or prune each other's points. Keep mount paths stable within each dataset. Ingestion keeps the original relative `source` for citations, so distinct paths can share a display name.

By default, ingestion keeps deleted files in the index. `--prune` removes missing files only within a successfully scanned and ingested directory. A single-file run never prunes. An unreadable directory aborts the scan before any writes.

Ingestion rejects a requested file or directory before accessing the collection if that path or any parent is a symlink, Windows junction or other reparse point. When scanning a directory, it skips links inside the tree and protects their original paths and descendants from pruning even if a link now points elsewhere.

For new or changed files, ingestion checks the bytes it parses against the initial file hash. A mismatch or invalid UTF-8 in a TXT file fails that file and preserves the previous points. Only explicit dates in the opening lines or the recognized document footer supply document-wide effective dates. Dates inside sections stay in the section text.

Older points with only a relative source have no verifiable root. Ingestion leaves them untouched and reports a matching path as failed, even if the content hashes agree. It checks possible relative names from parent directories, so an unrelated legacy name can also block a file. To migrate, index the authoritative source trees into a **separate empty collection**, verify the results, then switch readers. Keep the original collection for rollback. `--recreate` deletes the entire selected collection.

Run one ingestion writer per collection. Replacement writes new chunks before deleting the old points. Readers can briefly see both versions or a partial batch. On a write error, ingestion attempts to remove only newly written points. An interruption or failed cleanup can leave mixed or incomplete versions visible until the next successful run over the same files.

## License

No license has been specified. Choose a license before allowing others to reuse or redistribute this code.
