# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
- The maritime-curious public: people who want to see what is sailing now and what a ship or port is. They open the map, search a vessel or port, and read a vessel panel.
- Logistics and sustainability staff: check port calls and read a tank-to-wheel CO₂ estimate together with its basis and limits.
- Journalists and researchers: verify a vessel, a port call or a source, and cite the open data behind it.

Confirmed in the init interview (2026-12-15). Port and shipping professionals were offered and not selected.

## Product Purpose
SeaLaneLog is a free map of commercial shipping in European waters (mainly the Baltic and Norwegian waters, plus selected port approaches). It shows live AIS positions, derives port calls and voyages, and estimates vessel-level tank-to-wheel (TTW) CO₂ per hour and per nautical mile. It is built on openly published data, has no user accounts and no advertising, and is informational only.

## Positioning
- Auditable CO₂, tank-to-wheel only: every estimate shows its basis (AIS physics model or MRV-calibrated) and its limits. No well-to-wheel uplifts, no sea-routing distances and no cargo allocation (those belong to separate downstream tools).
- Privacy by design: only commercial vessels are processed. Leisure and sailing craft, military vessels, Class B transponders and non-vessel stations are discarded on arrival. Raw positions are kept 30 days, and vessels can be removed on request.
- Port calls, not just dots: derived arrivals, departures and stays per port next to the live map.

## Operating Context
- Operated by one person on their own server behind a Cloudflare Tunnel. The site is served from Cloudflare Pages with a worker that proxies the API; data lake on Cloudflare R2.
- Public site at sealanelog.leosforge.xyz; the repository is planned to go public under PolyForm Noncommercial 1.0.0 with issues open, pull requests possibly unmerged, and push restricted to the owner. It is a portfolio project and the data layers (derived tables, later Silver and Gold) are meant to feed a future project.
- Live feeds: Fintraffic/Digitraffic, BarentsWatch/Kystverket, Open Waters. Derived port calls from historic Danish and Norwegian files. Reference data: NGA World Port Index, UN/LOCODE, EMSA THETIS-MRV, OpenSanctions.
- Used on phones as much as on desktop, often with live data over mobile connections.

## Capabilities and Constraints
- Live vessel map with search, legend filters, layer settings (basemaps, seamarks, vectors, grid), a vessel drawer, port details and colour-vision palettes.
- Static pages: About (the documentation hub: sources, coverage, processing, CO₂ limits, update frequency), Impressum, Datenschutz, and Contact (form via Turnstile and Cloudflare Email Service).
- Live AIS stored since 13 December 2026; port calls since 1 December 2026. No archive of older tracks.
- AISHub is planned and not connected. No AISHub data is collected, stored or shown.
- Not for navigation, collision avoidance, search and rescue or other safety-critical use; the warning stays visible.
- Constraint: the cross-repo contract `CONTRACT_CARBON_AGENTS.md` and `frontend/public/_worker.js` behaviour are frozen unless the owner approves a change.
- Terminology: "tank-to-wheel (TTW)", "port call", "AIS", "Class B".
- Languages: the interface and all information and legal pages are available in English and German, with a language switch (saved in `sln_lang`, otherwise taken from the browser language). The Impressum and Datenschutz are German-binding because of the legal requirement; the English versions are translations. Brazilian Portuguese was asked for and is deferred: the owner wants to keep only English and German for now.
- Texts live in the code: English wording is the key in `frontend/src/i18n/`, `de.ts` holds the German; the About, Impressum and Datenschutz pages have a full version per language. A test fails when a used text has no German entry.
- Undecided: which accessibility standard is formally targeted. Existing code has colour-vision palettes, 44px touch targets and keyboard focus styles.

## Brand Commitments
- Display name: SeaLaneLog (owner decision 2026-12-25), as in the logo. Lowercase `sealanelog` stays in the domain, repository, bucket and unit names.
- Voice: plain and factual. No hype; every number shows its basis; limits and the "not for navigation" warning are stated directly.
- Identity: the Leosforge "Cut" kit (decided 2026-12-25): one block with one cut, SeaLaneLog's cut is a wave. Rules, colours and files in `docs/brand/BRAND.md` and `docs/brand/sealanelog/`; site icons, social image and fonts in `frontend/public/`; colour tokens in `frontend/src/brand-tokens.css`. The UI follows the system setting, light or dark, with a manual switch (`sln_theme` in local storage, no cookie); the accent is blue (`#2c60c8` on light, `#4f8ef3` on dark). Both themes meet WCAG AA for text and 3:1 for marks, and are tested under protanopia, deuteranopia and tritanopia (`frontend/tests/light-theme.test.mjs`). Fonts: Host Grotesk (headings) and Atkinson Hyperlegible Next (text), self-hosted.
- Colour never carries meaning alone: every status has a word or symbol, toggles show a tick, ship classes have their own hull shapes.

## Evidence on Hand
- Source list with licences and credit text: `docs/DATA_SOURCES.md` and the About page.
- Product facts and operating notes: `README.md`, `PROGRESS.md`, `docs/CONTACT_FORM.md`.
- No testimonials, usage numbers or press; do not invent any.

## Product Principles
1. Show the basis of every number and the limits of every estimate.
2. Collect and keep only what the service needs; commercial vessels only, no visitor profiles.
3. Say plainly what the data cannot do, and keep the "not for navigation" warning in view.
4. Say what is and is not collected, and since when; never imply history that does not exist.
5. Every reader should find the same information in their own language (English and German today; Brazilian Portuguese is deferred).

## Accessibility & Inclusion
- Users need the same information in English or German (delivered); Brazilian Portuguese was requested and is deferred.
- Colour-vision modes exist for the vessel palette; keep them working.
