.PHONY: up down logs ingest reingest test eval

up:        ## Build và chạy app + Qdrant
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f app

ingest:    ## Nạp tài liệu mới / đã thay đổi trong data/
	docker compose run --rm app python -m app.ingest --path data/ --prune

reingest:  ## Xóa collection và nạp lại toàn bộ
	docker compose run --rm app python -m app.ingest --path data/ --recreate

test:
	docker compose run --rm --no-deps app python -m pytest -q

eval:      ## Chấm điểm RAGAS (tốn token OpenAI)
	docker compose run --rm app python -m eval.run_ragas
