import { useEffect, useRef, useState, type FormEvent } from 'react'
import PageShell from './PageShell'
import { ContactEmail } from './operator'
import { useT } from '../i18n'

const SITE_KEY = import.meta.env.VITE_TURNSTILE_SITE_KEY?.trim() ?? ''
const TURNSTILE_SRC = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'

interface Turnstile {
  render: (element: HTMLElement, options: { sitekey: string; callback: (token: string) => void; 'expired-callback': () => void }) => string
  reset: (widget?: string) => void
}
declare global { interface Window { turnstile?: Turnstile } }

type Status = 'idle' | 'sending' | 'sent' | 'error'

/** Contact form. The bot check script loads only on this page, never on the map or the other pages. */
export default function Contact() {
  const t = useT()
  const widget = useRef<HTMLDivElement>(null)
  const widgetId = useRef<string | undefined>(undefined)
  const [token, setToken] = useState('')
  const [status, setStatus] = useState<Status>('idle')
  const [errorCode, setErrorCode] = useState('')

  useEffect(() => {
    if (!SITE_KEY) return
    const mount = () => {
      if (widget.current && window.turnstile && !widgetId.current) {
        widgetId.current = window.turnstile.render(widget.current, {
          sitekey: SITE_KEY, callback: setToken, 'expired-callback': () => setToken(''),
        })
      }
    }
    if (window.turnstile) mount()
    else {
      const script = document.createElement('script')
      script.src = TURNSTILE_SRC
      script.async = true
      script.onload = mount
      document.head.appendChild(script)
    }
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setStatus('sending')
    try {
      const response = await fetch('/api/contact', {
        method: 'POST',
        signal: AbortSignal.timeout(20000),
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          name: form.get('name'), email: form.get('email'), message: form.get('message'),
          website: form.get('website'), token,
        }),
      })
      if (!response.ok) {
        const body = await response.text().catch(() => '')
        let detail: { stage?: string; kind?: string; upstream?: number; code?: number; timeout?: boolean } = {}
        try { detail = JSON.parse(body) } catch { /* not from the contact handler */ }
        const known = [detail.stage, detail.kind, detail.upstream, detail.code, detail.timeout ? 'timeout' : ''].filter(Boolean)
        // A reply that is not the handler's JSON (an edge error page) shows a short sanitised excerpt instead.
        const excerpt = known.length ? '' : body.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 80)
        throw new Error([response.status, ...known, excerpt].filter(Boolean).join('/'))
      }
      setStatus('sent')
    } catch (error) {
      setStatus('error')
      setErrorCode(error instanceof Error ? error.message : '')
      setToken('')
      if (widgetId.current) window.turnstile?.reset(widgetId.current)
    }
  }

  return (
    <PageShell title={t('Contact')} path="/contact">
      <h1>{t('Contact')}</h1>
      <p>
        {t('Questions, corrections or reports about the data: write here or directly to')} <ContactEmail />.
        {' '}{t('To have a vessel removed, write “REMOVE”, its MMSI or IMO number, and since when or for which period you ask.')}
      </p>
      {!SITE_KEY ? (
        <p role="status">{t('The contact form is not available right now. Please write to')} <ContactEmail />.</p>
      ) : status === 'sent' ? (
        <p role="status"><strong>{t('Thank you, your message was sent.')}</strong> {t('I answer to the email address you gave; please check your spam folder if you do not see a reply.')}</p>
      ) : (
        <form onSubmit={submit} className="grid max-w-xl gap-4">
          <label className="grid gap-1">{t('Name (optional)')}
            <input name="name" maxLength={100} autoComplete="name" className="rounded border border-white/20 bg-slate-900 px-3 py-2" />
          </label>
          <label className="grid gap-1">{t('Email address (for the reply)')}
            <input name="email" type="email" required maxLength={200} autoComplete="email" className="rounded border border-white/20 bg-slate-900 px-3 py-2" />
          </label>
          <label className="grid gap-1">{t('Message')}
            <textarea name="message" required minLength={10} maxLength={2000} rows={7} className="rounded border border-white/20 bg-slate-900 px-3 py-2" />
          </label>
          {/* Honeypot: people never see or fill it. */}
          <label aria-hidden="true" className="absolute left-[-9999px]">Website
            <input name="website" tabIndex={-1} autoComplete="off" />
          </label>
          <div ref={widget} />
          <p className="text-sm text-slate-300">
            {t('Your details are used only to answer you and are not stored on this site. See the')} <a href="/datenschutz">{t('privacy notice')}</a> ({t('section 13')}).
          </p>
          <p className="text-sm text-slate-300">
            {t('You get no confirmation email. My reply comes from')} <ContactEmail />, {t('so please check your spam folder if you do not see it. This form is not for emergencies or safety-critical matters, and a reply is not guaranteed.')}
          </p>
          <button type="submit" disabled={!token || status === 'sending'}
            className="min-h-[44px] w-fit rounded-full border border-white/30 px-5 py-2 font-medium text-white hover:bg-white/10 disabled:opacity-50">
            {status === 'sending' ? t('Sending…') : t('Send')}
          </button>
          {status === 'error' && <p role="alert">{t('The message could not be sent')}{errorCode ? ` (code ${errorCode})` : ''}. {t('Please try again or write to')} <ContactEmail />.</p>}
        </form>
      )}
    </PageShell>
  )
}
