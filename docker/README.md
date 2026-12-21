# Docker setup

Run these commands from the repository root. Create `.env` from `.env.example` and set `OPENAI_API_KEY` before starting services or indexing documents.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose -f docker/compose.yml config --quiet
docker compose -f docker/compose.yml up -d --build --wait
docker compose -f docker/compose.yml run --rm app python -m app.ingest --path data/
```

The Streamlit service listens on `http://localhost:8501`. Stop the services with `docker compose -f docker/compose.yml down`.
