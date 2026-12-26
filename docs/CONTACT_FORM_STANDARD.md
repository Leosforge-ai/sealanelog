# Contact form standard (all Leosforge sites)

One standard for the contact forms of leosforge.xyz, SeaLaneLog, AirLaneLog and Faretakt (decided with the owner, item 159, 2026-12-26). Each repo keeps a copy of this file; change all copies together. PairSorter's site has no form (only a `mailto:` link) and is not part of this.

Structure, fields, limits, checks, mail format and behaviour are identical. The look follows each site's own identity (colours, type, buttons); only the structure is shared.

## Fields (order is part of the standard)

| # | Field (`name`) | Required | Limits | Notes |
| --- | --- | --- | --- | --- |
| 0 | `lang` (hidden) | static bilingual sites only | `de` or `en` | picks the language of the answer page; not on SPA sites |
| 1 | `name` | no | at most 100 characters, no control character at all (not even a line break) | `autocomplete="name"` |
| 2 | `email` | **yes** | valid address, at most 254 characters, no control character | `type="email"`, `autocomplete="email"`; becomes the Reply-To |
| 3 | `message` | **yes** | 10 to 2000 characters, no control characters except line breaks and tabs (C1 controls are refused too) | `rows` 8, `minlength` 10, `maxlength` 2000 |
| 4 | `website` (honeypot) | must stay empty | | hidden with the `trap` class, `aria-hidden`, `tabindex=-1`; a filled field gets the success answer and sends nothing |
| 5 | `cf-turnstile-response` | yes | at most 2048 characters | set by the widget; missing or too long is a failed bot check (403), not bad input |

Labels: DE `Name (freiwillig)`, `E-Mail-Adresse (für die Antwort)`, `Nachricht (10 bis 2000 Zeichen)`, button `Senden`; EN `Name (optional)`, `Email address (for the reply)`, `Message (10 to 2000 characters)`, button `Send`. Faretakt uses "du" in its own sentences, the others "Sie"; the labels are the same.

Why name is optional: the answer only needs the address; less data asked for. Why email is required: without it nobody can answer, and the Reply-To of every mail is then the visitor.

No privacy checkbox: the processing rests on Art. 6(1)(b)/(f) GDPR, not on consent, so a checkbox would suggest a consent that does not exist. Instead a short note sits above the button (class `form-note`) and links the privacy section on the form (DE: "E-Mail-Adresse und Nachricht sind nötig, damit ich antworten kann. Ich verwende sie nur dafür, die Seite speichert sie nicht (Datenschutzerklärung)."; EN: "Email address and message are needed so I can answer. I use them only for that, and the site does not store them (privacy notice).").

## Text on the page

Above the form, the same sentences on every site (DE: "Ihre Nachricht geht als E-Mail an mich. Die Seite speichert sie nicht. Zum Schutz vor Spam lädt nur diese Seite Cloudflare Turnstile. Was dabei verarbeitet wird, steht in der Datenschutzerklärung. Sie können auch direkt per E-Mail schreiben."; EN: "Your message reaches me as an email. The site does not store it. To protect against spam, only this page loads Cloudflare Turnstile. What is processed is described in the privacy notice. You can also write by email directly."). No claim about cookies there: the host sets a Cloudflare security cookie on some sites. A site may add one sentence of its own (SeaLaneLog: how to ask for a vessel's removal). Without JavaScript the check cannot run: a `noscript` hint points to the email address (static sites). Without a site key at build time the page shows only the email address. The answer pages are `noindex`.

## Human check

- Cloudflare Turnstile, the one existing widget `sealanelog-form` (public site key `0x4AAAAAAGxI2UlWJVWzzw5Z`, domain `leosforge.xyz`, covers all subdomains). No second widget.
- Mode managed (Cloudflare decides whether to show a challenge), explicit render, drawn in the theme the page shows (light, dark, else auto) and drawn again when the visitor switches the theme; language of the page; the script loads on the contact page only.
- Browsers send `Origin: null` with a form post under `Referrer-Policy: no-referrer`, which the Origin check would refuse; the contact pages therefore use `same-origin`.
- Server side: siteverify with the site's own secret, no IP passed on, and `success === true` **and** `hostname` equal to the request's hostname (an answer without a hostname is refused).

## Sending

- From `noreply@contact-form.leosforge.xyz` for every site (the sending subdomain that is onboarded and tested). The site is named in the subject and in the body, not in the sender.
- To `contact@leosforge.xyz`; Reply-To the visitor's `email`.
- Subject `<Site> Kontaktformular` with `<Site>` = `Leosforge`, `SeaLaneLog`, `AirLaneLog` or `Faretakt`. The subject is fixed text on purpose: the provider keeps subjects for 31 days (delivery metrics), so no message words go into it. (A variant with the first words of the message is possible, but then every privacy notice has to say so.)
- Body (changed 2026-12-26, item 159): one request with a `text` part and an `html` part (the Cloudflare Email Service REST API takes both and builds the multipart message). Same layout on every site, built by one `mailContent()` function that is copied unchanged into each handler:
  - Header: the site name and "Neue Nachricht über das Kontaktformular", under a 5 px line in the site's Cut mark colour (Leosforge `#f45c3b`, SeaLaneLog `#4f8ef3`, AirLaneLog `#e6b219`, Faretakt `#1fcf9c`, PairSorter `#c27aae`).
  - Fields as a list: Name (or "keine Angabe / not given"), E-Mail (a `mailto:` link in the HTML part), Sprache (only where the form knows it: the static bilingual sites and AirLaneLog's English page), Zeit (`dd.mm.yyyy, hh:mm (Europe/Berlin)`, the moment the function ran; no new data, the mail's Date header says the same).
  - Message: its own block with a coloured left edge, line breaks kept (`<br>` in HTML).
  - Footer: "Gesendet über das Kontaktformular auf <host>. Antworten geht an den Absender (Reply-To). Die Seite speichert diese Nachricht nicht. Nach Erledigung löschen, spätestens 3 Monate nach dem letzten Kontakt (siehe /datenschutz)."
  - HTML part: tables and inline styles only, no images, no remote resources, no links except the `mailto:`, no tracking; `color-scheme` meta plus a `prefers-color-scheme: dark` block for light and dark; every visitor value HTML-escaped (`& < > " '`). The text part has the same fields, unescaped, in aligned columns.
  - The subject, From, To and Reply-To are unchanged. No new data is collected or kept, so the privacy notices stay as they are.
- Cloudflare Email Service REST API, `POST /accounts/{id}/email/sending/send`, with the site's own token (`<SITE>_EMAIL_API_KEY`, Email Sending: Edit); account ID in `EMAIL_ACCOUNT_ID`; Turnstile secret `<SITE>_TURNSTILE_SECRET_KEY`. The sender and recipient are constants in the code (they are public); no address sits in a secret.
- Nothing is stored and nothing is logged.

## Checks (same order in every handler)

POST only; `Origin` equals the site's own origin (403); content type `application/x-www-form-urlencoded` (415); body at most 24 KiB and valid UTF-8 (413; a connection dropped mid-upload counts too); configuration present (412); exact field list, no duplicates, no unknown field (400); honeypot (success, nothing sent); field validation (400); token present (403); Turnstile (403, or 424 without a usable answer); send. An empty secret counts as missing, so the older secret name is then read. Timeouts 8 s (408). No rate-limiting rule of our own: Turnstile and the honeypot carry it (the zone has one WAF rule, used by SeaLaneLog; Faretakt additionally keeps its Worker rate limit of 5 per minute, code 429).

## Answer

Every outcome is a 303 redirect to a static page, never a 5xx and never JSON: the sent page ("Thank you", answer at the given address, check the spam folder) or the error page ("did not work", not sent and not stored, check length and address, 403 = bot check failed so reload, write directly by email, mention the number after `code=`). Codes: 400 fields, 403 bot check or origin, 408 timeout, 412 not configured, 413 too large, 415 not a form post, 424 no usable answer, 429 rate limit (Faretakt), four digits or more = Cloudflare's own API code.

## Privacy text

Each privacy notice has a section on the form that names: the fields (email, message, optional name), the Cloudflare function, the sender `noreply@contact-form.leosforge.xyz`, Cloudflare Email Service (31 days of delivery metadata, fixed subject, no content as email preview is off), deletion once dealt with (at the latest three months after the last contact), the legal basis, Turnstile (only on the contact page, IP address and browser features processed by Cloudflare, result only), the transfer basis and that the form is voluntary (direct email possible).

## Tests

Every repo tests: field list and order, limits, required fields, honeypot, Turnstile hostname, From/To/Reply-To/subject, no logging, redirects for every outcome, and the form markup against this table.

## This site

sealanelog.leosforge.xyz: React SPA; `frontend/src/pages/Contact.tsx` (page), `frontend/src/pages/ContactResult.tsx` (sent, error), function `frontend/public/_worker.js` (Pages project, secrets `SEALANELOG_EMAIL_API_KEY`, `SEALANELOG_TURNSTILE_SECRET_KEY`, `EMAIL_ACCOUNT_ID`); English and German by the app's language switch (German texts in `frontend/src/i18n/de.ts`); answer pages `/contact/sent`, `/contact/error?code=N`; the page keeps one site-specific sentence about vessel removal. Tests `frontend/tests/contact-worker.test.mjs`, `frontend/tests/contact-standard.test.mjs`, `frontend/tests/pages.test.mjs`.
