import type { ReactNode } from 'react'

/**
 * Operator details for the Impressum and the privacy notice. These are deliberately unfilled
 * template fields: the owner replaces them before publishing. No personal data lives in the repo.
 */
export const operator = {
  name: '[NAME]',
  street: '[STREET]',
  city: '[POSTCODE CITY]',
  email: '[EMAIL]',
  phone: '[PHONE optional]',
}

export const hasPlaceholders = Object.values(operator).some((value) => value.startsWith('['))

export function Fill({ children }: { children: ReactNode }) {
  const text = String(children)
  return text.startsWith('[') ? <mark className="placeholder">{text}</mark> : <>{text}</>
}

export function ContactEmail() {
  return operator.email.startsWith('[') ? <Fill>{operator.email}</Fill>
    : <a href={`mailto:${operator.email}`}>{operator.email}</a>
}

/** Visible until every operator field is filled, so an unfinished template cannot go live unnoticed. */
export function TemplateNotice() {
  if (!hasPlaceholders) return null
  return (
    <p className="notice" role="note">
      <strong>Template, not yet publishable.</strong> The highlighted <mark className="placeholder">[PLACEHOLDERS]</mark>{' '}
      must be replaced with the operator&rsquo;s details in <code>src/pages/operator.tsx</code>, and the text should be
      reviewed by the owner (and, if in doubt, a lawyer) before launch. It is a template, not legal advice.
    </p>
  )
}
