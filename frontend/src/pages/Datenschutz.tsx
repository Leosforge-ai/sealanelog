import PageShell from './PageShell'
import { ContactEmail, Fill, TemplateNotice, operator } from './operator'

/** Every host the browser contacts directly (not through this site's own origin). Kept in step with basemaps.ts by a test. */
export const thirdPartyHosts = [
  { host: 'tiles.openfreemap.org', href: 'https://openfreemap.org/', de: 'Kartenstil, Vektorkacheln, Schriften und Symbole der Basiskarten „Navy“ und „Chart“ (Standard beim ersten Aufruf)', en: 'style, vector tiles, fonts and sprites for the Navy and Chart basemaps (Navy is the default on first visit)' },
  { host: 'wms.gebco.net', href: 'https://www.gebco.net/', de: 'Tiefenschattierung der Basiskarte „Chart“', en: 'bathymetry shading of the Chart basemap' },
  { host: 'tiles.openseamap.org', href: 'https://www.openseamap.org/', de: 'Seezeichen-Ebene, sobald „Seamarks“ eingeschaltet ist (bei „Chart“ automatisch)', en: 'seamark layer once Seamarks is switched on (automatic with Chart)' },
  { host: 'tiles.maps.eox.at', href: 'https://s2maps.eu/', de: 'Satellitenkacheln der Basiskarte „Satellite“', en: 'satellite tiles of the Satellite basemap' },
]

export const storageKeys = [
  { key: 'osw_basemap', de: 'gewählte Basiskarte (navy, chart oder satellite)', en: 'chosen basemap (navy, chart or satellite)' },
  { key: 'osw_colour_mode', de: 'gewählter Farbmodus (z. B. Rot-Grün-sicher, hoher Kontrast)', en: 'chosen colour mode (e.g. red-green safe, high contrast)' },
]

function Hosts({ lang }: { lang: 'de' | 'en' }) {
  return (
    <div className="scroll-x" role="region" aria-label={lang === 'de' ? 'Drittanbieter' : 'Third-party hosts'} tabIndex={0}>
      <table>
        <thead><tr><th scope="col">Host</th><th scope="col">{lang === 'de' ? 'Zweck' : 'Purpose'}</th></tr></thead>
        <tbody>
          {thirdPartyHosts.map(({ host, href, de, en }) => (
            <tr key={host}><th scope="row"><a href={href}>{host}</a></th><td>{lang === 'de' ? de : en}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Keys({ lang }: { lang: 'de' | 'en' }) {
  return (
    <ul>
      {storageKeys.map(({ key, de, en }) => <li key={key}><code>{key}</code>: {lang === 'de' ? de : en}</li>)}
    </ul>
  )
}

export default function Datenschutz() {
  return (
    <PageShell title="Datenschutzerklärung" path="/datenschutz">
      <h1>Datenschutzerklärung</h1>
      <p className="lang">Privacy notice (GDPR). The German text is the binding version; an <a href="#en">English version</a> follows below. Stand: Dezember 2026.</p>
      <TemplateNotice />

      <h2>1. Verantwortlicher</h2>
      <p>
        <Fill>{operator.name}</Fill>, <Fill>{operator.street}</Fill>, <Fill>{operator.city}</Fill>, Deutschland.
        E-Mail: <ContactEmail />. Siehe auch das <a href="/impressum">Impressum</a>.
      </p>

      <h2>2. Kurzfassung</h2>
      <ul>
        <li>Es gibt keine Benutzerkonten und keine Registrierung.</li>
        <li>Die Anwendung setzt selbst <strong>keine Cookies</strong>, keine Tracking- oder Werbe-Technik. Sie speichert zwei Einstellungen im lokalen Speicher Ihres Browsers (Abschnitt 8).</li>
        <li>Beim Aufruf verarbeiten Cloudflare (Hosting, Proxy, Reichweitenmessung) und die Anbieter der Kartenkacheln technisch notwendige Verbindungsdaten, vor allem Ihre IP-Adresse (Abschnitte 3 bis 7).</li>
        <li>Schiffsdaten stammen aus öffentlichen AIS-Quellen, nicht von Besuchern.</li>
      </ul>

      <h2>3. Hosting und Auslieferung über Cloudflare</h2>
      <p>
        Die Website wird über Cloudflare Pages ausgeliefert und läuft über den Proxy und das Netzwerk von Cloudflare, Inc.
        (101 Townsend St, San Francisco, CA 94107, USA). Bei jedem Aufruf verarbeitet
        Cloudflare technisch notwendige Daten: IP-Adresse, Datum und Uhrzeit, aufgerufene Adresse (URL), Referrer, Browser- und
        Gerätekennung (User-Agent), übertragene Datenmenge und Statuscode. Das dient der Auslieferung, der Sicherheit
        (Abwehr von Angriffen und Missbrauch) und der Stabilität. Rechtsgrundlage ist Art. 6 Abs. 1 lit. f DSGVO (berechtigtes
        Interesse an einem sicheren und funktionierenden Betrieb). Mit Cloudflare besteht ein Auftragsverarbeitungsvertrag;
        eine Übermittlung in die USA stützt sich auf den EU-US Data Privacy Framework beziehungsweise Standardvertragsklauseln.
        Cloudflare kann zur Absicherung Sicherheits-Cookies setzen (z. B. <code>__cf_bm</code> bei aktivem Bot-Schutz); diese
        werden nicht von der Anwendung gesetzt und dienen nur der Gefahrenabwehr.
      </p>

      <h2>4. Cloudflare Web Analytics</h2>
      <p>
        Cloudflare fügt der Seite ein kleines Skript zur Reichweitenmessung ein (<code>static.cloudflareinsights.com</code>, Meldungen an
        <code> cloudflareinsights.com</code>). Es misst Seitenaufrufe und Ladezeiten (Web Vitals) sowie grobe Angaben wie Land, Browser und
        Betriebssystem. Nach Angaben von Cloudflare verwendet Web Analytics keine Cookies und keinen lokalen Speicher und
        verfolgt Besucher nicht seitenübergreifend. Wir nutzen die Auswertung nur, um Leistung und Nutzung der Seite
        zu verstehen. Rechtsgrundlage ist Art. 6 Abs. 1 lit. f DSGVO. Dem können Sie jederzeit unter der oben genannten
        Adresse widersprechen (Art. 21 DSGVO).
      </p>

      <h2>5. Zugriffsschutz (Cloudflare Access)</h2>
      <p>
        Ist der Zugang zur Seite oder zu Teilen davon mit Cloudflare Zero Trust Access geschützt, setzt Cloudflare nach der
        Anmeldung ein technisch notwendiges Sitzungs-Cookie (<code>CF_Authorization</code>). Es enthält ein signiertes Anmelde-Token
        und wird nur für die Dauer der Sitzung benötigt. Ohne Zugriffsschutz entsteht dieses Cookie nicht.
        Rechtsgrundlage ist Art. 6 Abs. 1 lit. f DSGVO und § 25 Abs. 2 Nr. 2 TDDDG.
      </p>

      <h2>6. Datenabruf über den eigenen Server (Cloudflare Tunnel)</h2>
      <p>
        Positionen, Häfen und Fahrzeugdetails holt Ihr Browser <em>nicht</em> direkt, sondern über die eigene Adresse dieser Seite
        (<code>/api/…</code> und <code>/ws/live</code>). Ein Cloudflare-Worker leitet nur eine feste Liste lesender Abfragen an den
        selbst betriebenen Server des Betreibers weiter, der über einen Cloudflare Tunnel erreichbar ist. Dabei werden nur wenige
        Kopfzeilen (z. B. Accept, Origin) weitergegeben, keine Cookies und nicht Ihre IP-Adresse. Der Server erhält die
        Koordinaten des sichtbaren Kartenausschnitts, ggf. die MMSI eines angeklickten Schiffs und Ihre Suchbegriffe. Diese
        Angaben können in technischen Protokollen des Servers erscheinen und sind nicht mit Ihrer Person verknüpft.
        Optional kann die Seite bei Ausfall des Servers einen älteren Schnappschuss (<code>latest_snapshot.json</code>) aus einem
        Cloudflare-R2-Speicher des Betreibers laden, falls dieser eingerichtet ist.
      </p>

      <h2>7. Kartenkacheln von Drittanbietern</h2>
      <p>
        Die Kartenebenen lädt Ihr Browser <strong>direkt</strong> von den folgenden Anbietern. Dabei erhalten diese zwangsläufig
        Ihre IP-Adresse, Browser-Kennung, den Referrer und die Koordinaten der angeforderten Kacheln (also grob den
        betrachteten Kartenausschnitt). Welche Anbieter kontaktiert werden, hängt von Ihrer Auswahl ab. Rechtsgrundlage ist
        Art. 6 Abs. 1 lit. f DSGVO (Darstellung der von Ihnen angeforderten Karte). Einige Anbieter können außerhalb der EU/des EWR sitzen;
        auf deren Verarbeitung haben wir keinen Einfluss, bitte beachten Sie ihre Datenschutzhinweise.
      </p>
      <Hosts lang="de" />
      <p>Weitere Drittanbieter-Ressourcen (Schriftarten-Dienste, CDNs, Werbe- oder Tracking-Dienste) werden nicht eingebunden.</p>

      <h2>8. Lokaler Speicher im Browser</h2>
      <p>
        Die Anwendung speichert ausschließlich auf Ihrem Gerät und ohne Übertragung an uns:
      </p>
      <Keys lang="de" />
      <p>
        Die Einträge enthalten keine personenbezogenen Daten, werden nur gelesen, um Ihre Einstellungen beim nächsten Besuch
        wiederherzustellen, und sind für die gewünschte Darstellung erforderlich (§ 25 Abs. 2 Nr. 2 TDDDG). Sie können sie jederzeit in
        den Browser-Einstellungen löschen. Es werden keine Cookies, kein Session Storage und keine IndexedDB-Datenbank der Anwendung angelegt.
      </p>

      <h2>9. Bilderkennung („Recognize“)</h2>
      <p>
        Mit der Funktion „Recognize“ wählen Sie auf Ihrem Gerät ein Foto (JPEG oder PNG, höchstens 10 MiB) und senden es per
        POST an <code>/api/recognize/image</code>. Auf der öffentlichen Seite lässt der Cloudflare-Worker nur lesende (GET) Abfragen
        einer festen Liste zu und beantwortet diese POST-Anfrage mit „403 Forbidden“, ohne sie an den Server des Betreibers weiterzuleiten.
        Das Bild wird dabei zwar als Teil der verschlüsselten Anfrage an Cloudflare übertragen (Abschnitt 3), aber vom Betreiber weder
        gespeichert noch ausgewertet, und die Seite meldet, dass die Erkennung nicht verfügbar ist. Bitte laden Sie keine Bilder hoch, die Personen zeigen.
        In einer selbst betriebenen Installation verarbeitet das Backend das Bild nur im Arbeitsspeicher und speichert es nicht.
      </p>

      <h2>10. Schiffsdaten (AIS)</h2>
      <p>
        Die Karte zeigt AIS-Daten, die Schiffe offen senden (Name, MMSI, Position, Kurs, Geschwindigkeit, Ziel), aus den auf
        der Seite <a href="/about#sources">Über OpenSeaWatch</a> genannten öffentlichen Quellen. Bei Sportbooten oder kleinen Schiffen kann
        ein Personenbezug möglich sein. Wir verarbeiten diese Daten auf Grundlage von Art. 6 Abs. 1 lit. f DSGVO (Information
        der Öffentlichkeit über den Schiffsverkehr). Wenn Sie als Eigner oder Betroffener eine Korrektur oder Entfernung
        wünschen, schreiben Sie an <ContactEmail />.
      </p>

      <h2>11. Speicherdauer</h2>
      <p>
        Cloudflare speichert Protokoll- und Analysedaten nach den eigenen Aufbewahrungsfristen. Die Anwendung selbst legt keine
        Besucherprofile an. Lokal gespeicherte Einstellungen bleiben bis zur Löschung durch Sie.
      </p>

      <h2>12. Ihre Rechte</h2>
      <p>
        Sie haben das Recht auf Auskunft (Art. 15), Berichtigung (Art. 16), Löschung (Art. 17), Einschränkung der Verarbeitung
        (Art. 18), Datenübertragbarkeit (Art. 20) und Widerspruch (Art. 21 DSGVO). Wenden Sie sich dazu an <ContactEmail />. Sie können
        sich außerdem bei einer Datenschutz-Aufsichtsbehörde beschweren, z. B. bei der für Ihren Wohnort oder den Sitz des Betreibers
        zuständigen. Eine automatisierte Entscheidungsfindung einschließlich Profiling findet nicht statt. Wir
        passen diese Erklärung an, wenn sich die Technik der Seite ändert.
      </p>

      <h2 id="en" lang="en">Privacy notice (English version)</h2>
      <div lang="en">
        <p className="lang">Courtesy translation. If the two versions differ, the German text applies.</p>
        <h3>1. Controller</h3>
        <p>
          <Fill>{operator.name}</Fill>, <Fill>{operator.street}</Fill>, <Fill>{operator.city}</Fill>, Germany. Email: <ContactEmail />.
        </p>

        <h3>2. In short</h3>
        <ul>
          <li>No user accounts or registration.</li>
          <li>The application sets <strong>no cookies</strong> of its own and uses no tracking or advertising technology. It keeps two settings in your browser&rsquo;s local storage (section 8).</li>
          <li>Cloudflare (hosting, proxy, traffic statistics) and the map tile providers process technically necessary connection data, above all your IP address (sections 3 to 7).</li>
          <li>Ship data comes from public AIS sources, not from visitors.</li>
        </ul>

        <h3>3. Hosting and delivery through Cloudflare</h3>
        <p>
          The site is served by Cloudflare Pages through Cloudflare&rsquo;s proxy and network. For each request Cloudflare processes your
          IP address, date and time, requested URL, referrer, user agent, data volume and status code, to deliver the site and keep it
          secure and stable (Art. 6(1)(f) GDPR, legitimate interest). A data processing agreement is in place; transfers to the USA rely on
          the EU-US Data Privacy Framework or standard contractual clauses. Cloudflare may set security cookies (for example <code>__cf_bm</code>
          when bot protection is on); the application does not set them.
        </p>

        <h3>4. Cloudflare Web Analytics</h3>
        <p>
          Cloudflare adds a small measurement script to the page (<code>static.cloudflareinsights.com</code>, reporting to <code>cloudflareinsights.com</code>).
          It records page views, load performance and coarse details such as country, browser and operating system. According to Cloudflare it uses
          no cookies or local storage and does not track visitors across sites. We use it only to understand performance and usage (Art. 6(1)(f) GDPR).
          You may object at any time (Art. 21 GDPR).
        </p>

        <h3>5. Access protection (Cloudflare Access)</h3>
        <p>
          If the site or parts of it are protected by Cloudflare Zero Trust Access, Cloudflare sets a strictly necessary session cookie
          (<code>CF_Authorization</code>) after sign-in. Without access protection it does not exist.
        </p>

        <h3>6. Data from the operator&rsquo;s own server (Cloudflare Tunnel)</h3>
        <p>
          Your browser does not fetch positions, ports or vessel details directly. It asks this site&rsquo;s own address (<code>/api/…</code> and <code>/ws/live</code>);
          a Cloudflare Worker passes only a fixed list of read-only requests on to the operator&rsquo;s self-hosted server, which is reached through a Cloudflare Tunnel.
          Only a few headers (such as Accept and Origin) are passed on, no cookies and not your IP address. The server receives the visible map area, the MMSI of a
          vessel you click and your search terms; these may appear in technical server logs and are not linked to you. If set up, the site can also load an older
          snapshot (<code>latest_snapshot.json</code>) from the operator&rsquo;s Cloudflare R2 storage when the server is down.
        </p>

        <h3>7. Map tiles from third parties</h3>
        <p>
          Your browser loads the map layers <strong>directly</strong> from the providers below, which therefore receive your IP address, browser identifier,
          referrer and the coordinates of the tiles requested (roughly the area you are viewing). Which providers are contacted depends on your choices
          (Art. 6(1)(f) GDPR). Some may be located outside the EU/EEA and we do not control their processing; please see their own privacy information.
        </p>
        <Hosts lang="en" />
        <p>No font services, CDNs, advertising or tracking services are embedded.</p>

        <h3>8. Local storage in your browser</h3>
        <p>The application stores only on your device and never sends it to us:</p>
        <Keys lang="en" />
        <p>
          These entries contain no personal data, are read only to restore your settings, and are necessary for the display you asked for (§ 25(2) no. 2 TDDDG).
          Delete them in your browser settings at any time. The application creates no cookies, session storage or IndexedDB data.
        </p>

        <h3>9. Image recognition (&ldquo;Recognize&rdquo;)</h3>
        <p>
          You pick a photo (JPEG or PNG, up to 10 MiB) on your device; the browser sends it by POST to <code>/api/recognize/image</code>. On the public site the
          Cloudflare Worker allows only a fixed list of read-only (GET) requests and answers this POST with &ldquo;403 Forbidden&rdquo; without forwarding it to the
          operator&rsquo;s server. The image is therefore transmitted to Cloudflare as part of the encrypted request (section 3) but is neither stored nor analysed by the operator,
          and the page reports that recognition is unavailable. Please do not upload images showing people. In a self-hosted installation the backend processes the
          image in memory only and does not save it.
        </p>

        <h3>10. Vessel data (AIS)</h3>
        <p>
          The map shows AIS data that ships broadcast openly (name, MMSI, position, course, speed, destination) from the public sources listed under{' '}
          <a href="/about#sources">About</a>. For leisure craft or small vessels this can relate to a person. We process it under Art. 6(1)(f) GDPR (informing the
          public about shipping). If you are an owner or otherwise affected and want a correction or removal, write to <ContactEmail />.
        </p>

        <h3>11. Retention</h3>
        <p>Cloudflare keeps log and analytics data under its own retention rules. The application creates no visitor profiles. Local settings stay until you delete them.</p>

        <h3>12. Your rights</h3>
        <p>
          You have the rights of access (Art. 15), rectification (16), erasure (17), restriction (18), portability (20) and objection (21 GDPR); contact <ContactEmail />.
          You may also complain to a data protection authority, for example the one responsible for your place of residence or the operator&rsquo;s seat. There is no automated
          decision-making or profiling. We will update this notice if the site&rsquo;s technology changes.
        </p>
      </div>
    </PageShell>
  )
}
