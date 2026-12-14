/** Operator details for the Impressum and the privacy notice. */
export const operator = {
  name: 'Operator Name',
  careOf: 'c/o Example Office',
  street: 'Example Street 1',
  city: '12345 Example City',
  country: 'Deutschland',
  countryEn: 'Germany',
  email: 'contact@leosforge.xyz',
}

export function ContactEmail() {
  return <a href={`mailto:${operator.email}`}>{operator.email}</a>
}

/** One-line address, used in running text. */
export const addressLine = `${operator.careOf}, ${operator.street}, ${operator.city}`
