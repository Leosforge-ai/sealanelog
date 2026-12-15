SHELL := /bin/bash
.PHONY: dev seed-ports import-mrv flush-lake clean-drift replay smoke-live test deploy-pages block-mmsi purge-blocklist

SPEED ?= 60
export SPEED

# Pages project defaults to the name in frontend/wrangler.toml; override per call,
# e.g. PAGES_PROJECT=sealanelog make deploy-pages.
PAGES_PROJECT ?= $(shell sed -n 's/^name *= *"\(.*\)"/\1/p' frontend/wrangler.toml)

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

# Silver/Gold stationary-drift tables; pass DRIFT_ARGS='--database copy.duckdb --start ...'.
clean-drift:
	cd backend && uv run python -m app.db.drift_pipeline $(DRIFT_ARGS)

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
	cd frontend && npm run build && node --test "tests/*.test.mjs"

deploy-pages:
	cd frontend && npm run build && test -s dist/_worker.js && npx wrangler pages deploy dist --no-bundle --project-name $(PAGES_PROJECT)

# MMSI blocklist: removal requests (see backend/app/blocklist.py).
block-mmsi:
	@test -n "$(MMSI)" && test -n "$(REASON)" || { echo "Set MMSI and REASON (optional SOURCE)."; exit 2; }
	cd backend && uv run python -m app.blocklist add --mmsi "$(MMSI)" --reason "$(REASON)" --source "$(or $(SOURCE),operator)"

purge-blocklist:
	cd backend && uv run python -m app.blocklist purge
