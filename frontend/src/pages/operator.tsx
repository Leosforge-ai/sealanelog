/**
 * Operator details for the Impressum and the privacy notice. The personal fields come from the build
 * environment (`VITE_OPERATOR_*`, set in the untracked `.env.production.local`), so they never live in git.
 */
const env = import.meta.env
const field = (value: string | undefined) => value?.trim() ?? ''

export const operator = {
  name: field(env.VITE_OPERATOR_NAME),
  careOf: field(env.VITE_OPERATOR_CARE_OF),
  street: field(env.VITE_OPERATOR_STREET),
  city: field(env.VITE_OPERATOR_CITY),
  country: 'Deutschland',
  countryEn: 'Germany',
  email: 'contact@leosforge.xyz',
}

export function ContactEmail() {
  return <a href={`mailto:${operator.email}`}>{operator.email}</a>
}

/** One-line address, used in running text. */
export const addressLine = [operator.careOf, operator.street, operator.city].filter(Boolean).join(', ')
