import { PRODUCT_NAME } from '../brand'
import PageShell from './PageShell'
import { useLang } from '../i18n'
import { ContactEmail, addressLine, operator } from './operator'

// No block "Verantwortlich nach § 18 Abs. 2 MStV": the site is informational (live open data, no editorial articles or opinion).
function ImpressumDe() {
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
    </PageShell>
  )
}

function ImpressumEn() {
  return (
    <PageShell title="Impressum" path="/impressum">
      <h1>Impressum (legal notice)</h1>
      <p className="lang">Legal notice under § 5 DDG. The German text is binding; this is an English version of it.</p>

      <h2>Information under § 5 DDG</h2>
      <p>
        {operator.name}<br />
        {operator.careOf}<br />
        {operator.street}<br />
        {operator.city}<br />
        {operator.countryEn}
      </p>

      <h2>Contact</h2>
      <p>Email: <ContactEmail /><br />Contact form: <a href="/contact">/contact</a></p>

      <h2>Liability for content</h2>
      <p>
        {PRODUCT_NAME} shows vessel, port and emission data taken automatically from open sources. I strive for accuracy but cannot
        guarantee completeness, timeliness or correctness. The information is <strong>not for navigation</strong> or for safety-critical
        decisions. I respond to reports of incorrect data at the email address above.
      </p>

      <h2>Liability for links</h2>
      <p>
        This site links to third-party offers (see <a href="/about#sources">data sources</a>) whose content I do not control.
        The respective provider is always responsible for that content.
      </p>

      <h2>Copyright and data licences</h2>
      <p>
        The data and map tiles used are under the licences of their providers, for example CC BY 4.0 (Fintraffic/Digitraffic) and
        CC BY-NC-SA 4.0 (EOX Sentinel-2 cloudless). The credits are on the page <a href="/about#sources">About {PRODUCT_NAME}</a> and
        in the map footer.
      </p>

      <h2>Data protection</h2>
      <p>Information on the processing of personal data is in the <a href="/datenschutz">privacy notice</a>.</p>
    </PageShell>
  )
}

export default function Impressum() {
  const { lang } = useLang()
  return lang === 'de' ? <ImpressumDe /> : <ImpressumEn />
}
