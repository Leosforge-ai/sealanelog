# Web Analytics only with consent

Owner decision of 2026-12-25: Cloudflare Web Analytics measures nothing until the visitor clicks Accept in the banner.

- `frontend/public/consent.js` shows the banner (Accept and Decline, equal weight), keeps the choice in `localStorage` (`sln_consent`, versioned, no cookie), treats Do Not Track and Global Privacy Control as Decline and adds `static.cloudflareinsights.com/beacon.min.js` after Accept. The "Statistics settings" button in the legal links of every page reopens the choice; a withdrawal takes effect on the next page load.
- `frontend/vite.config.ts` writes the tag of `consent.js` into `index.html` with the public token (32 hex, not a secret): `VITE_CF_BEACON_TOKEN` if set, else, in the production build, the token of the Web Analytics site sealanelog.leosforge.xyz (manual setup, created 2026-12-26). Tests and previews have no token unless it is set: no banner, no beacon. The Pages project's own Web Analytics (automatic injection) is off.
- The site sends no Content-Security-Policy header today, so there is nothing to widen. If one is added, it needs `script-src https://static.cloudflareinsights.com` and `connect-src https://cloudflareinsights.com`, nothing more for analytics.
- `frontend/tests/consent.test.mjs` drives a headless browser (set `PLAYWRIGHT_DIR` and `CHROME_HEADLESS`, else it is skipped) and asserts that no request goes to a cloudflareinsights.com host before Accept or after Decline.

Cloudflare side: add the site in Web Analytics with the **manual setup** (JS snippet), copy the public token. Switch **off** the automatic setup (Pages project, Metrics) when the banner goes live: the automatic setup injects the beacon into every page before any banner can run. Until then the site runs without consent, as it did before.
