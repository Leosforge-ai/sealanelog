# Contributing

SeaLaneLog is a portfolio and learning project, maintained by one person with AI assistance. **Issues are welcome. Pull requests may not be merged**, even good ones, because the project's design and data decisions stay with the maintainer. A PR that is not merged is not a judgement of its quality.

The code is under the [PolyForm Noncommercial 1.0.0](LICENSE) licence: you can read, run and learn from it, and use it for noncommercial purposes. Commercial use needs written permission (contact@leosforge.xyz).

## Where to write what

| You want to | Do this |
| --- | --- |
| Report a wrong port, vessel type, number or map problem | Open an issue with the **Data or map problem** template |
| Report a bug in the site or code | Open an issue with the **Bug report** template |
| Suggest an improvement | Open an issue with the **Idea** template |
| Ask for a vessel to be removed | Email contact@leosforge.xyz or use the [contact form](https://sealanelog.leosforge.xyz/contact). Do not open a public issue; write `REMOVE`, the MMSI or IMO number, and since when or for which period you ask |
| Report a security problem | See [SECURITY.md](SECURITY.md). Do not open a public issue |

Please write in English or German, and follow the [code of conduct](CODE_OF_CONDUCT.md).

## Writing a good issue

A good issue says what you saw, where, and what you expected, so it can be checked without a conversation.

**Data or map problem (example)**

> **Title:** Port of Hanko shown as anchorage, vessel 230xxxxxx listed as arrived twice
> **Where:** sealanelog.leosforge.xyz, vessel panel > Port Calls
> **What I saw:** two arrivals within 20 minutes, 14 Dec 2026, around 10:15 and 10:34 UTC
> **What I expected:** one arrival
> **Evidence:** screenshot attached, MMSI 230xxxxxx

**Bug report (example)**

> **Title:** Legend filter stays active after closing the Layers sheet on iPhone
> **Steps:** 1. Open the map on a phone. 2. Legend > tap Tanker. 3. Open Layers, close it.
> **Expected:** filter badge shows 1 and filter stays
> **Actual:** filter is cleared
> **Device and browser:** iPhone 14, Safari 17

**Idea (example)**

> **Title:** Show port call counts per day for a chosen port
> **Why:** to compare port activity over a week
> **Rough idea:** a small bar chart in the port details panel

Leave out personal details, and do not paste secrets, tokens or private addresses.

## If you still send a pull request

- Open an issue first and link it, so the change is discussed before the work.
- Keep it to one topic and say what you changed and why.
- Run the checks from the repository root: `make test` (backend tests, lint, frontend typecheck, build and tests).
- Do not change `CONTRACT_CARBON_AGENTS.md` or the database columns of existing tables; those are frozen (see `AGENTS.md`).
- Add or update tests for behaviour you change.
- Add a line under `Unreleased` in `CHANGELOG.md`.

## Commit messages

Short summary in the imperative, then a line on why when it is not obvious.

```
Fix duplicate port calls within 30 minutes of each other

Two geofence entries for the same port closer than 30 minutes now merge,
as described in the About page.
```

Commits made with an AI assistant carry a `Co-Authored-By:` trailer naming it.

## Working agreements for this repository

- Work on a branch, push it, and open a pull request against `main`. Nothing is committed straight to `main`.
- Merges, releases and deploys happen only with the maintainer's approval.
- `AGENTS.md` holds the rules for AI agents (phase-gated work, tests, secrets, data boundaries).
- `PROGRESS.md` records what each phase changed and how it was verified.
- Never commit `.env` files, keys, tokens or data files. CI runs a secret scan on every push.
