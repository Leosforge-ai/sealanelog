# Versions and releases

SeaLaneLog uses one version number for the whole repository (backend, frontend and data model), written as `MAJOR.MINOR.PATCH` ([Semantic Versioning](https://semver.org/)). It lives in `backend/pyproject.toml` and `frontend/package.json`, which must always match; the site footer shows it.

## What counts as the public interface

A change is judged by its effect on these, and only these:

1. **The API**: every `/api/...` path, its parameters and response fields, and the `/ws/live` messages.
2. **The Gold data model**: the Gold tables and columns, their meaning and units, and the snapshot layout in the lake (`gold/snapshot=YYYY-MM-DD/<table>.parquet`).
3. **The contract** with the Carbon-Agents repository (`CONTRACT_CARBON_AGENTS.md`). It is frozen; any change to it is a major change.
4. **Data promises**: what is collected, retention periods and removal rules, as stated in the privacy notice and on the About page.
5. **Configuration**: the names and meaning of environment variables.

Everything else (the map's look, internal modules, tests, tooling) is not part of the interface.

## What raises what

| Bump | When | Examples |
| --- | --- | --- |
| **MAJOR** (x.0.0) | A change that can break someone relying on the interface | an API field or path removed or renamed; a unit or meaning changed; a Gold column removed or renamed; a new snapshot layout; any change to the contract; a configuration variable removed or renamed; keeping data longer than promised |
| **MINOR** (0.x.0) | Something new that keeps working for existing users, or a correction of historic data | a new endpoint, field, Gold table or column; a new data source; a new page, language or map layer; shorter retention or stricter privacy; a fix that changes past Gold results (a data correction) |
| **PATCH** (0.0.x) | No change to the interface or to historic data | bug fixes, wording and documentation, performance, dependency updates without interface change, visual tweaks |

Rules that settle the unclear cases:

- **Before 1.0**, a breaking change raises the MINOR number (0.1.0 to 0.2.0) and is marked **Breaking** in the changelog. From 1.0 it raises MAJOR.
- **Data corrections** are at least MINOR, even when no code interface changes, because the weekly snapshots then differ from earlier ones. The release notes name the affected tables and dates.
- **A removal request** changes data but not the rules, so it needs no release.
- **Security fixes** are released as PATCH as soon as possible, even alone.
- **When two rules apply, the higher bump wins.**

## When we reach 1.0

When the Gold model has stayed unchanged for at least eight weeks of snapshots, the removal process has been used for real, and the API fields are documented.

## How to release

1. Make sure `main` is green.
2. In one pull request: move the `Unreleased` entries in `CHANGELOG.md` under the new version with today's date, and set the same version in `backend/pyproject.toml` and `frontend/package.json` (then `uv lock` in `backend/`).
3. After merging, tag `main` and push the tag:

   ```sh
   git switch main && git pull
   git tag -a v0.2.0 -m "SeaLaneLog 0.2.0"
   git push origin v0.2.0
   ```

4. The `Release` workflow checks that the tag matches both version files and that the changelog has a section for it, then publishes a GitHub Release with that section plus the list of merged pull requests.
5. Deploy by hand as today: `make deploy-pages` for the site, and for backend changes `uv sync` and a restart of `sealanelog-api` (back up `data/hot_buffer.duckdb` first when the database or DuckDB changes). Deployment stays manual on purpose: the backend is self-hosted, and deploying the site from CI would need a Cloudflare token stored in GitHub.

## Changelog style

`CHANGELOG.md` follows [Keep a Changelog](https://keepachangelog.com/): sections Added, Changed, Fixed, Removed, Security and Data, newest version first, plain sentences a user understands. Pull requests add their line under `Unreleased`.
