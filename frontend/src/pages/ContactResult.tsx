import { useEffect } from 'react'
import PageShell from './PageShell'
import { ContactEmail } from './operator'
import { useT } from '../i18n'

/** The answer pages stay out of search results. */
function useNoindex() {
  useEffect(() => {
    const meta = document.createElement('meta')
    meta.name = 'robots'
    meta.content = 'noindex,follow'
    document.head.appendChild(meta)
    return () => meta.remove()
  }, [])
}

/** Where the contact function sends the visitor after a message went out (docs/CONTACT_FORM_STANDARD.md). */
export function ContactSent() {
  const t = useT()
  useNoindex()
  return (
    <PageShell title={t('Thank you')} path="/contact/sent">
      <h1>{t('Thank you')}</h1>
      <p>{t('Your message is on its way. I will answer at the email address you gave; please check your spam folder if you do not see a reply.')}</p>
      <p><a href="/">{t('Back to the map')}</a></p>
    </PageShell>
  )
}

/** Where the contact function sends the visitor when nothing was sent; the number after `code=` names the reason. */
export function ContactError() {
  const t = useT()
  useNoindex()
  return (
    <PageShell title={t('That did not work')} path="/contact/error">
      <h1>{t('That did not work')}</h1>
      <p>
        {t('Your message was not sent and not stored. Check the length (10 to 2000 characters) and the email address and try again, or write to me directly at')} <ContactEmail />.
        {' '}{t('The number 403 means the bot check failed: reload the page and try again. If you write, please mention the number after “code=” in the address bar.')}
      </p>
      <p><a href="/contact">{t('Back to the form')}</a></p>
    </PageShell>
  )
}

export default ContactSent
