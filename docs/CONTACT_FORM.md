# Contact form

The form follows the standard shared by all Leosforge sites: `docs/CONTACT_FORM_STANDARD.md`.

`/contact` shows a form once `VITE_TURNSTILE_SITE_KEY` is set at build time (the public site key of the widget `sealanelog-form`); without it the page shows only the email address. The form is a plain HTML post to `POST /api/contact`, handled in `frontend/public/_worker.js`: origin, content-type and size checks, an exact field list (`name`, `email`, `message`, `website`, `cf-turnstile-response`), a honeypot field, Cloudflare Turnstile verification (hostname must be this site's), then one email (subject `SeaLaneLog Kontaktformular`, Reply-To the visitor's required `email`) from `noreply@contact-form.leosforge.xyz` to `contact@leosforge.xyz` through the Cloudflare Email Service REST API (`POST /accounts/{id}/email/sending/send`). Nothing is stored or logged by the site. Every outcome is a 303 redirect to `/contact/sent` or `/contact/error?code=N` (pages of the app, never a 5xx or JSON). The privacy notice covers the form in section 13.

## Pages variables and secrets (production)

| Name | Type | Value |
| --- | --- | --- |
| `SEALANELOG_TURNSTILE_SECRET_KEY` | secret | Secret key of the Turnstile widget `sealanelog-form` (the older name `TURNSTILE_SECRET_KEY` is read if the new one is missing) |
| `SEALANELOG_EMAIL_API_KEY` | secret | Cloudflare API token with the permission Email Sending: Edit (the older name `EMAIL_API_TOKEN` is read if the new one is missing) |
| `EMAIL_ACCOUNT_ID` | text | Cloudflare account ID (32 hex characters) |

`CONTACT_FROM` and `CONTACT_TO` are no longer read: sender and recipient are constants in the worker (changed 2026-12-26, item 159). They can be deleted from the Pages project after the deploy.

The public site key goes into the untracked `.env.production.local` as `VITE_TURNSTILE_SITE_KEY`; the build then shows the form.

## Not verified end to end

The worker route is covered by unit tests with mocked Turnstile and email responses (`frontend/tests/contact-worker.test.mjs`), the page by `frontend/tests/contact-standard.test.mjs`. The first real message after the change has to be sent after the deploy.
