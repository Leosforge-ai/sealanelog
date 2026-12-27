import PageShell from './PageShell'
import { useT } from '../i18n'

/** Shown by 404.html, which Pages serves with status 404 for every path that is neither the map nor a page. */
export default function NotFound() {
  const t = useT()
  return (
    <PageShell title={t('Page not found')} path="/404">
      <h1>{t('Page not found')}</h1>
      <p>{t('There is no page at this address.')}</p>
      <p><a href="/">{t('Back to the map')}</a></p>
    </PageShell>
  )
}
