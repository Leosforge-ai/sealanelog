import { useEffect, type ReactNode } from 'react'
import lockup from '../assets/sealanelog-lockup-dark.svg'
import LegalLinks from '../components/LegalLinks'
import { PRODUCT_NAME } from '../brand'
import { LanguageSwitch, useT } from '../i18n'
import { APP_VERSION, RELEASES_URL } from '../version'

/** Shared frame for the static pages: a way back to the map, the content, and the legal footer. */
export default function PageShell({ title, path, children, wide = false }: {
  title: string; path: string; children: ReactNode; wide?: boolean
}) {
  const t = useT()
  useEffect(() => {
    document.title = `${title} · ${PRODUCT_NAME}`
  }, [title])
  return (
    <div className="page text-ink">
      <header className="page-bar">
        <div className={`mx-auto flex ${wide ? 'max-w-[76rem]' : 'max-w-[50rem]'} items-center justify-between gap-3 px-4 py-2`}>
          <a href="/" className="flex min-h-[44px] items-center rounded-lg">
            <img src={lockup} alt={PRODUCT_NAME} height="24" className="h-6 w-auto flex-none" />
          </a>
          <nav aria-label={t('Site')} className="flex items-center gap-2 text-sm font-medium">
            <LanguageSwitch className="mr-1 text-xs text-ink-2" />
            <a href="/analysis" aria-current={path.startsWith('/analysis') ? 'page' : undefined}
              className="rounded-full px-3 py-1.5 text-ink hover:bg-sunken aria-[current=page]:bg-sunken aria-[current=page]:underline aria-[current=page]:underline-offset-4 min-h-[44px] content-center">
              {t('Analysis')}
            </a>
            <a href="/about" aria-current={path === '/about' ? 'page' : undefined}
              className="rounded-full px-3 py-1.5 text-ink hover:bg-sunken aria-[current=page]:bg-sunken aria-[current=page]:underline aria-[current=page]:underline-offset-4 min-h-[44px] content-center">
              {t('Docs')}
            </a>
            <a href="/" className="rounded-full border border-line-strong px-3 py-1.5 text-ink hover:bg-sunken min-h-[44px] content-center">
              <span aria-hidden="true">← </span>{t('Map')}
            </a>
          </nav>
        </div>
      </header>
      <main className={wide ? 'doc doc-wide' : 'doc'}>{children}</main>
      <footer className="border-t border-line">
        <nav aria-label={t('About and legal')} className={`mx-auto ${wide ? 'max-w-[76rem]' : 'max-w-[50rem]'} px-4 py-5 text-sm text-ink-2 [&_a]:inline-block [&_a]:min-h-[44px] [&_a]:py-3`}>
          <LegalLinks current={path} />
          <span aria-hidden="true"> · </span><a href="/">{t('Map')}</a>
          <span aria-hidden="true"> · </span><a href={RELEASES_URL}>v{APP_VERSION}</a>
        </nav>
      </footer>
    </div>
  )
}
