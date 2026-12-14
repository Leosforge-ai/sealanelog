import PageShell from './PageShell'
import { ContactEmail, Fill, TemplateNotice, operator } from './operator'

export default function Impressum() {
  return (
    <PageShell title="Impressum" path="/impressum">
      <h1>Impressum</h1>
      <p className="lang">Legal notice under § 5 DDG. German text is binding; an English summary follows below.</p>
      <TemplateNotice />

      <h2>Angaben gemäß § 5 DDG</h2>
      <p>
        <Fill>{operator.name}</Fill><br />
        <Fill>{operator.street}</Fill><br />
        <Fill>{operator.city}</Fill><br />
        Deutschland
      </p>

      <h2>Kontakt</h2>
      <p>
        E-Mail: <ContactEmail /><br />
        Telefon: <Fill>{operator.phone}</Fill>
      </p>

      <h2>Verantwortlich für den Inhalt nach § 18 Abs. 2 MStV</h2>
      <p>
        <Fill>{operator.name}</Fill>, Anschrift wie oben.
      </p>

      <h2>Haftung für Inhalte</h2>
      <p>
        OpenSeaWatch zeigt automatisch aus offenen Quellen übernommene Schiffs-, Hafen- und Emissionsdaten. Wir
        bemühen uns um Richtigkeit, können aber für Vollständigkeit, Aktualität und Richtigkeit keine Gewähr übernehmen.
        Die Angaben sind <strong>nicht zur Navigation</strong> oder für sicherheitsrelevante Entscheidungen bestimmt.
        Auf Hinweise zu fehlerhaften Daten reagieren wir unter der oben genannten E-Mail-Adresse.
      </p>

      <h2>Haftung für Links</h2>
      <p>
        Diese Seite verlinkt auf Angebote Dritter (siehe <a href="/about#sources">Datenquellen</a>), auf deren Inhalte wir
        keinen Einfluss haben. Für diese fremden Inhalte ist stets der jeweilige Anbieter verantwortlich.
      </p>

      <h2>Urheberrecht und Datenlizenzen</h2>
      <p>
        Die verwendeten Daten und Kartenkacheln stehen unter den Lizenzen ihrer Anbieter, etwa CC BY 4.0
        (Fintraffic/Digitraffic) und CC BY-NC-SA 4.0 (EOX Sentinel-2 cloudless). Die Quellenangaben stehen auf der
        Seite <a href="/about#sources">Über OpenSeaWatch</a> und in der Kartenfußzeile.
      </p>

      <h2>Datenschutz</h2>
      <p>Informationen zur Verarbeitung personenbezogener Daten finden Sie in der <a href="/datenschutz">Datenschutzerklärung</a>.</p>

      <h2 id="en" lang="en">English summary</h2>
      <p lang="en">
        Operator and person responsible under § 5 DDG: <Fill>{operator.name}</Fill>, <Fill>{operator.street}</Fill>,{' '}
        <Fill>{operator.city}</Fill>, Germany. Contact: <ContactEmail />, phone <Fill>{operator.phone}</Fill>. The site
        shows automatically collected open data without warranty and is not for navigation. Third-party links and data
        are under their providers&rsquo; responsibility and licences (see <a href="/about#sources">About</a>). See the{' '}
        <a href="/datenschutz">privacy notice</a> for data protection.
      </p>
    </PageShell>
  )
}
