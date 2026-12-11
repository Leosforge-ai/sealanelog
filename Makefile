SHELL := /bin/bash
.PHONY: dev seed-ports import-mrv flush-lake replay smoke-live test deploy-pages

SPEED ?= 60
export SPEED

dev:
	@set -m; \
	(cd backend && exec uv run python -m app.main) & api=$$!; \
	(cd frontend && exec npm run dev) & vite=$$!; \
	trap 'kill -TERM -- -$$api -$$vite 2>/dev/null || true; wait "$$api" "$$vite" 2>/dev/null || true' EXIT; \
	trap 'exit 130' INT; trap 'exit 143' TERM; \
	wait -n "$$api" "$$vite"

seed-ports:
	@test -n "$$UNLOCODE_FILE" || { echo "Set UNLOCODE_FILE to an extracted UN/LOCODE CSV."; exit 2; }; \
	args=(--locode "$$(realpath -m -- "$$UNLOCODE_FILE")"); \
	if [[ -n "$$WPI_FILE" ]]; then args+=(--wpi-file "$$(realpath -m -- "$$WPI_FILE")"); fi; \
	cd backend && uv run python -m app.ingestion.ports_seeder --write "$${args[@]}"

import-mrv:
	@test -n "$$MRV_FILE" && test -n "$$MRV_YEAR" || { echo "Set MRV_FILE and MRV_YEAR."; exit 2; }; \
	file="$$(realpath -m -- "$$MRV_FILE")"; \
	cd backend && uv run python -m app.ingestion.thetis_mrv --file "$$file" --year "$$MRV_YEAR"

flush-lake:
	cd backend && uv run python -m app.db.lake_flusher

replay:
	@test -n "$$REPLAY_FILE" || { echo "Set REPLAY_FILE to a DMA CSV or NOAA GeoParquet."; exit 2; }; \
	file="$$(realpath -m -- "$$REPLAY_FILE")"; \
	cd backend && uv run python -m app.ingestion.replay --file "$$file" --speed "$$SPEED"

smoke-live:
	@cd backend && PYTHONPATH=.. uv run --quiet python -m scripts.smoke_live

test:
	cd backend && uv run pytest -q
	cd backend && uv run ruff check .
	cd frontend && npm run typecheck
	cd frontend && npm run build && node --test tests/pages-worker.test.mjs

deploy-pages:
	cd frontend && npm run build && test -s dist/_worker.js && npx wrangler pages deploy dist --no-bundle
