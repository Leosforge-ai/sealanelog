export const legalLinks = [
  { href: '/about', label: 'About' },
  { href: '/impressum', label: 'Impressum' },
  { href: '/datenschutz', label: 'Datenschutz' },
  { href: '/contact', label: 'Contact' },
] as const

/** About, Impressum and privacy: reachable from the map view, the mobile Layers sheet and every page. */
export default function LegalLinks({ className = '', current }: { className?: string; current?: string }) {
  return (
    <span className={className}>
      {legalLinks.map(({ href, label }, index) => (
        <span key={href}>
          {index > 0 && <span aria-hidden="true"> · </span>}
          <a href={href} className="underline-offset-2 hover:underline focus-visible:underline"
            aria-current={current === href ? 'page' : undefined}>{label}</a>
        </span>
      ))}
    </span>
  )
}
