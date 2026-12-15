# Contact form

`/contact` shows a form once `VITE_TURNSTILE_SITE_KEY` is set at build time; without it the page shows only the email address. The form posts to `POST /api/contact`, handled in `frontend/public/_worker.js`: origin and size checks, a honeypot field, Cloudflare Turnstile verification, then one email through the Cloudflare Email Service REST API (`POST /accounts/{id}/email/sending/send`). Nothing is stored or logged by the site. The privacy notice covers it in section 13.

## Pages variables and secrets (production)

| Name | Type | Value |
| --- | --- | --- |
| `TURNSTILE_SECRET_KEY` | secret | Secret key of the Turnstile widget |
| `EMAIL_API_TOKEN` | secret | Cloudflare API token with the permission Email Sending: Edit |
| `EMAIL_ACCOUNT_ID` | text | Cloudflare account ID |
| `CONTACT_FROM` | text | Sender on the onboarded domain, for example `noreply@leosforge.xyz` |
| `CONTACT_TO` | text | The mailbox that receives messages (a verified destination address on the free plan) |

The public site key goes into the untracked `.env.production.local` as `VITE_TURNSTILE_SITE_KEY`; the build then shows the form.

## Not verified end to end

The worker route is covered by unit tests with mocked Turnstile and email responses. The first real message has to be sent after the dashboard steps above.
