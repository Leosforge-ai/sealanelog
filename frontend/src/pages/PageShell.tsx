import { useEffect, type ReactNode } from 'react'
import { logos } from '../assets/logos'
import { ThemeCycle } from '../components/ThemeSwitch'
import { useTheme } from '../hooks/useTheme'
import LegalLinks from '../components/LegalLinks'
import { PRODUCT_NAME } from '../brand'
import { LanguageSwitch, useT } from '../i18n'
import { APP_VERSION, RELEASES_URL } from '../version'

/** Shared frame for the static pages: a way back to the map, the content, and the legal footer. */
export default function PageShell({ title, path, children, wide = false }: {
  title: string; path: string; children: ReactNode; wide?: boolean
}) {
  const t = useT()
  const { theme } = useTheme()
  useEffect(() => {
    document.title = `${title} · ${PRODUCT_NAME}`
  }, [title])
  return (
    <div className="page text-ink">
      <header className="page-bar">
        <div className={`mx-auto flex ${wide ? 'max-w-[76rem]' : 'max-w-[50rem]'} flex-wrap items-center justify-between gap-x-3 px-4 py-1`}>
          <a href="/" className="flex min-h-[44px] items-center rounded-lg">
            <img src={logos[theme].lockup} alt={PRODUCT_NAME} height="24" className="h-6 w-auto flex-none" />
          </a>
          <nav aria-label={t('Site')} className="flex flex-wrap items-center gap-x-1 text-sm font-medium whitespace-nowrap sm:gap-x-2">
            <LanguageSwitch className="mr-1 text-xs text-ink-2" />
            <ThemeCycle />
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
