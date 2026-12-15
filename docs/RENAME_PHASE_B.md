# Rename to Sealanelog: phase B runbook

Phase A (done) renamed everything that needs no Cloudflare dashboard work: package names, FastAPI title, logger mark, User-Agent and `Digitraffic-User`, log file `data/logs/sealanelog.log`, `sln_` localStorage keys (with one-time migration), `SEALANELOG_PUBLIC_ORIGIN` (old `OPENSEAWATCH_PUBLIC_ORIGIN` still read, with a deprecation warning), and the `sealanelog-*` systemd units.

Phase B moves the three Cloudflare-side names. Order matters: each step is deployable on its own and the old name keeps working until its removal step.

## Where the old names still live (change these in phase B)

| Name | Location | Single place to change |
| --- | --- | --- |
| Pages project `openseawatch` | `frontend/wrangler.toml` `name`; `make deploy-pages` reads it | `frontend/wrangler.toml` |
| `openseawatch.pages.dev` in CORS | `backend/app/config.py` (`PAGES_PROJECT`, `cors_origin_regex`), `.env.example`, unit `CORS_ORIGIN_REGEX` in `deploy/systemd/sealanelog-api.service` | `PAGES_PROJECT` plus the regex |
| R2 bucket `openseawatch-data` | `backend/app/config.py` `R2_BUCKET_NAME` (tests import it), `.env.example` `R2_BUCKET`, the owner's `.env` `R2_BUCKET` | `R2_BUCKET_NAME` |
| API hostname `openseawatch.leosforge.xyz` | `frontend/.env.production` (`VITE_API_BASE_URL`, `VITE_WS_URL`, `VITE_R2_PUBLIC_URL`), unit `SEALANELOG_PUBLIC_ORIGIN`, Pages variable `API_ORIGIN`, tunnel public hostname | `.env.production` plus the unit |
| `PROJECT_SPEC.md` line on `wrangler.toml` | docs | follow `wrangler.toml` |

Frozen, do not edit: `CONTRACT_CARBON_AGENTS.md` (its example `r2://openseawatch-data/events/voyages.parquet` is a contract fixture; tell the Carbon-Agents owner about the bucket change instead). History: `docs/progress/*`, `docs/brand/*` (old logo exploration) and past `PROGRESS.md` entries keep the old name.

`frontend/public/_worker.js` hard-codes no old name; it reads only `API_ORIGIN`, `CF_ACCESS_CLIENT_ID`, `CF_ACCESS_CLIENT_SECRET`, `ALLOW_PUBLIC_VOYAGES_CONTEXT` and the `ASSETS` binding.

## a. New Pages project `sealanelog`

1. `cd frontend && npx wrangler pages project create sealanelog --production-branch main`. This works with the wrangler login the deploy already uses, so the owner is not needed unless that login lacks Pages write permission.
2. Production variables and secrets (Pages, Settings, Variables and secrets), names only: `API_ORIGIN`, `CF_ACCESS_CLIENT_ID`, `CF_ACCESS_CLIENT_SECRET` (both secrets), and `ALLOW_PUBLIC_VOYAGES_CONTEXT` only if it is set on the old project. Copy values from the old project's dashboard; they cannot be read back through the CLI. `API_ORIGIN` gets the new API hostname after step c.
3. Set `name = "sealanelog"` in `frontend/wrangler.toml`, run `make deploy-pages`, open `https://sealanelog.pages.dev` through Access.
4. Owner: in the Pages project, Custom domains, remove `sealanelog.leosforge.xyz` from the old project if attached and add it to the new one (Cloudflare then re-points the DNS record).
5. Owner: in Zero Trust, Access, Applications, add `sealanelog.pages.dev` and `*.sealanelog.pages.dev` to the application protecting the site, with the same policies.
6. Update `PAGES_PROJECT` and the CORS regex in `backend/app/config.py`, `.env.example` and the unit, restart `sealanelog-api` (`systemctl --user restart sealanelog-api`), verify `/api/health` and a browser load.
7. After a week without problems: delete the old `openseawatch` Pages project.

## b. New R2 bucket `sealanelog-data`

1. Create the bucket (dashboard, or `npx wrangler r2 bucket create sealanelog-data`).
2. The backend authenticates with `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY`. If that API token is scoped to `openseawatch-data` only (check Cloudflare, R2, Manage API tokens), the owner must create a new token that covers `sealanelog-data` (Object Read and Write; delete is needed for the blocklist purge) and put the two new values in `.env`. Easiest: a token scoped to both buckets during the copy, then a token for the new bucket only.
3. Copy every object, prefixes `reference/`, `events/`, `ais/` (all `dt=.../hour=...` partitions), `live/` and `_healthcheck/`. Suggested: `rclone sync r2-old:openseawatch-data r2-new:sealanelog-data --checksum` with two rclone remotes on the R2 S3 endpoint, or Cloudflare R2 Super Slurper. Compare `rclone check` output and object counts.
4. Stop writers briefly: `systemctl --user stop sealanelog-api`, run the sync once more, set `R2_BUCKET=sealanelog-data` in `.env` and `R2_BUCKET_NAME` in `config.py`, start the API. Check `/api/health` shows `lake_base_uri` `r2://sealanelog-data` and `make flush-lake` writes there.
5. Update the public bucket or custom domain if `VITE_R2_PUBLIC_URL` points at one (today it is the API hostname).
6. Tell the Carbon-Agents owner the new `parquet_uri` base; the contract text stays frozen.
7. Keep the old bucket read-only for two to four weeks, then delete it.

## c. New API hostname (for example `sealanelog-api.leosforge.xyz`)

1. Tunnel public hostname: Zero Trust, Networks, Tunnels, the tunnel run by `sealanelog-tunnel`, Public hostnames, add `sealanelog-api.leosforge.xyz` with service `http://127.0.0.1:8007`. This creates the DNS route. Keep the old hostname.
2. Access: add the new hostname to the application that protects the API, with the same service token policy (the token Pages sends as `CF_ACCESS_CLIENT_ID` / `CF_ACCESS_CLIENT_SECRET`).
3. Set the Pages variable `API_ORIGIN=https://sealanelog-api.leosforge.xyz` on the production environment, update `frontend/.env.production` and `SEALANELOG_PUBLIC_ORIGIN` in the unit (reinstall: `cp deploy/systemd/sealanelog-api.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user restart sealanelog-api`), redeploy Pages.
4. Verify: site loads, live vessels stream over `/ws/live`, no 401/403 in `journalctl --user -u sealanelog-tunnel`.
5. Remove the old hostname from the tunnel and from Access once step 4 holds.

## d. Old site host `openseawatch.leosforge.xyz`

1. Add a Cloudflare redirect rule (Rules, Redirect Rules) `openseawatch.leosforge.xyz/*` to `https://sealanelog.leosforge.xyz/${1}`, status 301. Keep it behind Access or let the redirect run before Access (a bypass rule on the redirect path).
2. After a few weeks, remove the host from Access and from the CORS regex (`openseawatch` alternative), then delete the DNS record.

## e. Local folder `/home/leo/lharaujo/openseawatch`

Recommendation: do not rename yet; it is cosmetic and nothing public depends on it. A rename touches:
- `WorkingDirectory=` and `ExecStart=` in the three installed units (`%h/lharaujo/openseawatch/openseawatch/backend`), then `daemon-reload` and a restart (about 20 s API downtime).
- Orca workspace registration for the repo and the git worktrees under `/home/leo/orca/workspaces/openseawatch` (each worktree stores an absolute path in `.git`; run `git worktree repair` after moving, and re-add the folder in Orca).
- The backend virtualenv (`backend/.venv` has absolute shebangs; run `uv sync --reinstall` or recreate it) and `frontend/node_modules/.bin` links.
- Any scripts or shell history with the absolute path, and the `.wrangler/` cache.
If done, do it in one sitting: stop units, `mv`, repair worktrees, edit units, start.

## f. External registrations to update (owner)

- BarentsWatch: the API client name/description at the BarentsWatch client registration (id.barentswatch.no). The client id and secret stay.
- Fintraffic Digitraffic: no registration; the `Digitraffic-User: Sealanelog/1.0` header is already sent. Tell them only if you agreed a contact earlier.
- Open Waters: account/project name and the contact address in the dashboard if it shows one.
- EMSA THETIS-MRV: public download, no registration; nothing to update unless an account was created.
- OpenSanctions: public bulk download, nothing unless an API key or contact was registered.
- GitHub repository name (already `sealanelog`), Cloudflare account labels (tunnel name, Access application and service token names), and the `contact@leosforge.xyz` mailbox that the User-Agent advertises.

## .env keys

No environment variable read from `.env` carried the old prefix. The only renamed variable is `OPENSEAWATCH_PUBLIC_ORIGIN` (now `SEALANELOG_PUBLIC_ORIGIN`), which lived in the systemd unit, not in `.env`; if you also set it in `.env`, rename it there. Phase B changes the value of `R2_BUCKET`, and possibly `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`.

## Status (2026-12-15, switch done)

Phase B is switched over; only the retirement of the old resources remains.

- Pages project `sealanelog` serves `sealanelog.leosforge.xyz` and `sealanelog.pages.dev`; deploy with `make deploy-pages` (`PAGES_PROJECT=openseawatch make deploy-pages` still reaches the old project).
- API hostname `sealanelog-api.leosforge.xyz` runs through the tunnel `openseawatch-api` (ID `268a041a-de23-4742-b3a5-6eca7dba5eac`, run by the `sealanelog-tunnel` unit). Pages reaches it through the secrets `API_ORIGIN`, `CF_ACCESS_CLIENT_ID`, `CF_ACCESS_CLIENT_SECRET`.
- R2: the backend writes to `sealanelog-data` (`R2_BUCKET_NAME`, `.env` `R2_BUCKET`). The final delta copy matched 50 objects, 104,827,603 bytes. `openseawatch-data` is no longer written to.
- The CORS regex still allows the `openseawatch` names during the waiting period.
- Lesson: Vite reads env files from the repository root (`envDir` in `frontend/vite.config`), so the root `.env.production` sets `VITE_API_BASE_URL`, `VITE_WS_URL` and `VITE_R2_PUBLIC_URL`, not `frontend/.env.production`. A stale value there sent the websocket to the old host.
- `_worker.js` answers `/ws/live` and bare `/api` with 403 unless the request is a websocket upgrade or an allowed path; that 403 in a browser address bar is expected.

Owner clean-up, after the waiting period: delete the old Pages project `openseawatch` (about one week), the old API hostname and Access entries, then the bucket `openseawatch-data` (two to four weeks) and its entry in the R2 token. Afterwards drop the `openseawatch` alternatives from the CORS regex (`config.py`, unit, `.env.example`). Tell the Carbon-Agents owner the base is now `r2://sealanelog-data`.
