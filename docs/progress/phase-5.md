# Phase 5 backend recognition

Verified local main and the initial branch HEAD both resolved to 2b8ac64f8cf6d535d5303063ceff89a1b0f3a51d975dc30f4a27fa06056eddb8.

## Files

- `backend/app/engines/mid_table.py` contains all 292 distinct MID allocations from the [ITU GLAD table](https://www.itu.int/gladapp/Allocation/MIDs). MID 306 returns NL because the same MID covers BQ, CW and SX.
- `backend/app/engines/recognition.py` resolves flags, maps AIS categories and infers the locked vessel classes. Verified EU MRV labels take precedence. Container capacity bands use 180 m and 300 m cutoffs. The AIS cargo fallback uses hull dimensions to estimate container and bulk classes, and the AIS tanker fallback defaults to oil tanker. The four detectors return canonical anomaly records. Dark-gap detection takes the nearest-port distance at the last known position.
- `backend/app/engines/cv_classifier.py` loads and caches the optional CPU model on demand and returns the highest scoring SeaShips class.
- `backend/app/api/routes_events.py` serves persisted anomalies, most recent first, with optional severity and limit filters.
- `backend/app/api/routes_recognize.py` validates JPEG/PNG structure and limits uploads to 10 MiB and 25 megapixels. The configured adapter decodes pixels with Pillow.
- `backend/app/main.py` registers both routers and allows CORS POST.
- `backend/pyproject.toml` and `backend/uv.lock` add python-multipart.
- `backend/tests/test_recognition.py` adds 49 tests across the MID, vessel classes, anomalies and API endpoints.
- `docs/progress/phase-5.md` records verification and integration context.

## Verification

- `git rev-parse HEAD` and `git rev-parse main` both exited 0 and matched the authorized SHA before editing.
- `export API_PORT=8005 && cd backend && uv run pytest -q && uv run ruff check .` exited 0. Pytest reported 59 passed and one Starlette warning about its httpx-backed TestClient. Ruff reported `All checks passed!`.
- `cd backend && API_PORT=8005 PYTHONPATH=. uv run --with onnx --with onnxruntime --with Pillow python /tmp/openseawatch-phase5-onnx-smoke.py` exited 0. The temporary smoke script used a generated six-logit ONNX model and the real CPU runtime. JPEG and PNG both returned HTTP 200 and the expected class and confidence.
- `git diff --cached --check` exited 0. Tests used temporary DuckDB paths and in-process HTTP clients.

## Configuration and integration

Without `CV_MODEL_PATH`, valid uploads return HTTP 200 with `weights_not_configured`. For inference, install the optional CPU `onnxruntime` and Pillow packages and set `CV_MODEL_PATH` to an ONNX classifier. The expected model takes one float32 NCHW RGB image, scaled to [0, 1], and returns a [1, 6] logit tensor in SeaShips class order. Dynamic height or width defaults to 224. Restart the backend when replacing weights in place. Trained model accuracy was outside the smoke check.

Expected shared merge touchpoints are the imports and router registrations in `backend/app/main.py`, its CORS methods, and the dependency manifest and lockfile if other phases add packages. Live integration needs an AIS ingestion callback for position and identity comparisons, access to the nearest-port distance, and a single-writer queue for anomaly persistence and derived vessel fields. The assigned Phase 1 files exclude those changes. The anomaly endpoint currently reads only records already in DuckDB.
