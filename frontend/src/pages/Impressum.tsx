import { PRODUCT_NAME } from '../brand'
import PageShell from './PageShell'
import { ContactEmail, addressLine, operator } from './operator'

// No block "Verantwortlich nach § 18 Abs. 2 MStV": the site is informational (live open data, no editorial articles or opinion).
export default function Impressum() {
  return (
    <PageShell title="Impressum" path="/impressum">
      <h1>Impressum</h1>
      <p className="lang">Legal notice under § 5 DDG. German text is binding; an English summary follows below.</p>

      <h2>Angaben gemäß § 5 DDG</h2>
      <p>
        {operator.name}<br />
        {operator.careOf}<br />
        {operator.street}<br />
        {operator.city}<br />
        {operator.country}
      </p>

      <h2>Kontakt</h2>
      <p>E-Mail: <ContactEmail /><br />Kontaktformular: <a href="/contact">/contact</a></p>

      <h2>Haftung für Inhalte</h2>
      <p>
        {PRODUCT_NAME} zeigt automatisch aus offenen Quellen übernommene Schiffs-, Hafen- und Emissionsdaten. Ich bemühe mich
        um Richtigkeit, kann aber für Vollständigkeit, Aktualität und Richtigkeit keine Gewähr übernehmen.
        Die Angaben sind <strong>nicht zur Navigation</strong> oder für sicherheitsrelevante Entscheidungen bestimmt.
        Auf Hinweise zu fehlerhaften Daten reagiere ich unter der oben genannten E-Mail-Adresse.
      </p>

      <h2>Haftung für Links</h2>
      <p>
        Diese Seite verlinkt auf Angebote Dritter (siehe <a href="/about#sources">Datenquellen</a>), auf deren Inhalte ich
        keinen Einfluss habe. Für diese fremden Inhalte ist stets der jeweilige Anbieter verantwortlich.
      </p>

      <h2>Urheberrecht und Datenlizenzen</h2>
      <p>
        Die verwendeten Daten und Kartenkacheln stehen unter den Lizenzen ihrer Anbieter, etwa CC BY 4.0
        (Fintraffic/Digitraffic) und CC BY-NC-SA 4.0 (EOX Sentinel-2 cloudless). Die Quellenangaben stehen auf der
        Seite <a href="/about#sources">Über {PRODUCT_NAME}</a> und in der Kartenfußzeile.
      </p>

      <h2>Datenschutz</h2>
      <p>Informationen zur Verarbeitung personenbezogener Daten finden Sie in der <a href="/datenschutz">Datenschutzerklärung</a>.</p>

      <h2 id="en" lang="en">English summary</h2>
      <p lang="en">
        Operator under § 5 DDG: {operator.name}, {addressLine}, {operator.countryEn}. Contact: <ContactEmail /> or the <a href="/contact">contact form</a>. The site
        shows automatically collected open data without warranty and is not for navigation. Third-party links and data
        are under their providers&rsquo; responsibility and licences (see <a href="/about#sources">About</a>). See the{' '}
        <a href="/datenschutz">privacy notice</a> for data protection.
      </p>
    </PageShell>
  )
}
