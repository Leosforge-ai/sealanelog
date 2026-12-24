import { useEffect, type ReactNode } from 'react'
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
    <div className="page text-slate-200">
      <header className="page-bar">
        <div className={`mx-auto flex ${wide ? 'max-w-[76rem]' : 'max-w-[50rem]'} items-center justify-between gap-3 px-4 py-2`}>
          <a href="/" className="flex min-h-[44px] items-center gap-1.5 rounded-lg text-sm font-bold text-white hover:text-cyan-100">
            <img src="/logo-mark.svg" alt="" aria-hidden="true" width="24" height="24" className="h-6 w-6 flex-none" />
            {PRODUCT_NAME}
          </a>
          <nav aria-label={t('Site')} className="flex items-center gap-2 text-sm font-medium">
            <LanguageSwitch className="mr-1 text-xs text-slate-300" />
            <a href="/analysis" aria-current={path.startsWith('/analysis') ? 'page' : undefined}
              className="rounded-full px-3 py-1.5 text-slate-100 hover:bg-white/10 aria-[current=page]:bg-white/10 aria-[current=page]:text-white min-h-[44px] content-center">
              {t('Analysis')}
            </a>
            <a href="/about" aria-current={path === '/about' ? 'page' : undefined}
              className="rounded-full px-3 py-1.5 text-slate-100 hover:bg-white/10 aria-[current=page]:bg-white/10 aria-[current=page]:text-white min-h-[44px] content-center">
              {t('Docs')}
            </a>
            <a href="/" className="rounded-full border border-white/20 px-3 py-1.5 text-slate-100 hover:bg-white/10 min-h-[44px] content-center">
              <span aria-hidden="true">← </span>{t('Map')}
            </a>
          </nav>
        </div>
      </header>
      <main className={wide ? 'doc doc-wide' : 'doc'}>{children}</main>
      <footer className="border-t border-white/15">
        <nav aria-label={t('About and legal')} className={`mx-auto ${wide ? 'max-w-[76rem]' : 'max-w-[50rem]'} px-4 py-5 text-sm text-slate-300 [&_a]:inline-block [&_a]:min-h-[44px] [&_a]:py-3`}>
          <LegalLinks current={path} />
          <span aria-hidden="true"> · </span><a href="/">{t('Map')}</a>
          <span aria-hidden="true"> · </span><a href={RELEASES_URL}>v{APP_VERSION}</a>
        </nav>
      </footer>
    </div>
  )
}
