import { LanguageSwitch, useLang, useT } from '../i18n'

export const legalLinks = [
  { href: '/about', label: 'About' },
  { href: '/impressum', label: 'Impressum' },
  { href: '/datenschutz', label: 'Datenschutz' },
  { href: '/contact', label: 'Contact' },
] as const

/** About, Impressum and privacy: reachable from the map view, the mobile Layers sheet and every page; Leosforge, the site the project belongs to, last. */
export default function LegalLinks({ className = '', current }: { className?: string; current?: string }) {
  const t = useT()
  const { lang } = useLang()
  return (
    <span className={className}>
      {legalLinks.map(({ href, label }, index) => (
        <span key={href}>
          {index > 0 && <span aria-hidden="true"> · </span>}
          <a href={href} className="underline-offset-2 hover:underline focus-visible:underline"
            aria-current={current === href ? 'page' : undefined}>{t(label)}</a>
        </span>
      ))}
      <span className="consent-only"><span aria-hidden="true"> · </span><button type="button" className="linkbtn" data-consent-open>{t('Statistics settings')}</button></span>
      <span aria-hidden="true"> · </span><LanguageSwitch />
      <span aria-hidden="true"> · </span><a href={lang === 'de' ? 'https://www.leosforge.xyz/' : 'https://www.leosforge.xyz/en/'}
        className="underline-offset-2 hover:underline focus-visible:underline">Leosforge</a>
    </span>
  )
}
