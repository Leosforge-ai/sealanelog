import { useEffect, useRef } from 'react'
import PageShell from './PageShell'
import { ContactEmail } from './operator'
import { useTheme } from '../hooks/useTheme'
import { useLang, useT } from '../i18n'

/** The public Turnstile site key, set at build time (`VITE_TURNSTILE_SITE_KEY`). Without it the page shows only the email address. */
const SITE_KEY = import.meta.env.VITE_TURNSTILE_SITE_KEY?.trim() ?? ''
const TURNSTILE_SRC = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'

interface Turnstile {
  render: (element: HTMLElement, options: { sitekey: string; theme: string; language: string }) => string
  remove: (widget: string) => void
}
declare global { interface Window { turnstile?: Turnstile } }

/** Draws the widget in the theme and language the page shows, and again when either changes. The script loads on this page only. */
function useTurnstile(box: React.RefObject<HTMLDivElement | null>, theme: string, language: string) {
  useEffect(() => {
    if (!SITE_KEY || !box.current) return
    const element = box.current
    let widget = ''
    const draw = () => { if (window.turnstile && !widget) widget = window.turnstile.render(element, { sitekey: SITE_KEY, theme, language }) }
    let script = document.querySelector<HTMLScriptElement>('script[data-turnstile]')
    if (!script) {
      script = document.createElement('script')
      script.src = TURNSTILE_SRC
      script.async = true
      script.dataset.turnstile = ''
      document.head.appendChild(script)
    }
    if (window.turnstile) draw()
    else script.addEventListener('load', draw)
    return () => {
      script?.removeEventListener('load', draw)
      if (widget) window.turnstile?.remove(widget)
    }
  }, [box, theme, language])
}

/** Contact form (docs/CONTACT_FORM_STANDARD.md): a plain form post to /api/contact; the answer is /contact/sent or /contact/error. */
export default function Contact() {
  const t = useT()
  const { lang } = useLang()
  const { theme } = useTheme()
  const box = useRef<HTMLDivElement>(null)
  useTurnstile(box, theme, lang)
  return (
    <PageShell title={t('Contact')} path="/contact">
      <h1>{t('Contact')}</h1>
      <p>
        {t('Questions, corrections or reports about the data: write here or directly to')} <ContactEmail />.
        {' '}{t('To have a vessel removed, write “REMOVE”, its MMSI or IMO number, and since when or for which period you ask.')}
      </p>
      {!SITE_KEY ? (
        <p role="status">{t('The contact form is not available right now. Please write to')} <ContactEmail />.</p>
      ) : (
        <>
          <p>
            {t('Your message reaches me as an email. The site does not store it. To protect against spam, only this page loads Cloudflare Turnstile. What is processed is described in the')}{' '}
            <a href="/datenschutz#contact-form">{t('privacy notice')}</a>.
            {' '}{t('This form is not for emergencies or safety-critical matters, and a reply is not guaranteed.')}
          </p>
          <form className="contact grid max-w-xl gap-4" method="post" action="/api/contact" acceptCharset="utf-8">
            <p className="grid gap-1">
              <label htmlFor="name">{t('Name')} <span className="muted">{t('(optional)')}</span></label>
              <input id="name" name="name" type="text" maxLength={100} autoComplete="name" className="rounded border border-line-strong bg-surface px-3 py-2" />
            </p>
            <p className="grid gap-1">
              <label htmlFor="email">{t('Email address')} <span className="muted">{t('(for the reply)')}</span></label>
              <input id="email" name="email" type="email" maxLength={254} autoComplete="email" required className="rounded border border-line-strong bg-surface px-3 py-2" />
            </p>
            <p className="grid gap-1">
              <label htmlFor="message">{t('Message')} <span className="muted">{t('(10 to 2000 characters)')}</span></label>
              <textarea id="message" name="message" rows={8} minLength={10} maxLength={2000} required className="rounded border border-line-strong bg-surface px-3 py-2" />
            </p>
            {/* Honeypot: people never see or fill it. */}
            <div className="trap absolute left-[-9999px]" aria-hidden="true">
              <label htmlFor="website">{t('Please leave empty')}</label>
              <input id="website" name="website" type="text" tabIndex={-1} autoComplete="off" />
            </div>
            <div ref={box} />
            <p className="muted form-note text-sm text-ink-2">
              {t('Email address and message are needed so I can answer. I use them only for that, and the site does not store them')} (<a href="/datenschutz#contact-form">{t('privacy notice')}</a>).
            </p>
            <p>
              <button type="submit" className="min-h-[44px] w-fit rounded-full border border-line-strong px-5 py-2 font-medium text-ink hover:bg-sunken">{t('Send')}</button>
            </p>
          </form>
        </>
      )}
    </PageShell>
  )
}
