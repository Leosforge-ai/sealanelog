import { PRODUCT_NAME } from '../brand'
import PageShell from './PageShell'
import { useLang } from '../i18n'
import { ContactEmail, addressLine, operator } from './operator'

/** Every host the browser contacts directly (not through this site's own origin). Kept in step with basemaps.ts by a test. */
export const thirdPartyHosts = [
  { host: 'tiles.openfreemap.org', href: 'https://openfreemap.org/', de: 'Kartenstil, Vektorkacheln, Schriften und Symbole der Basiskarten „Navy“ und „Chart“ (Standard beim ersten Aufruf)', en: 'style, vector tiles, fonts and sprites for the Navy and Chart basemaps (Navy is the default on first visit)' },
  { host: 'wms.gebco.net', href: 'https://www.gebco.net/', de: 'Tiefenschattierung der Basiskarte „Chart“', en: 'bathymetry shading of the Chart basemap' },
  { host: 'tiles.openseamap.org', href: 'https://www.openseamap.org/', de: 'Seezeichen-Ebene, sobald „Seamarks“ eingeschaltet ist (bei „Chart“ automatisch)', en: 'seamark layer once Seamarks is switched on (automatic with Chart)' },
  { host: 'tiles.maps.eox.at', href: 'https://s2maps.eu/', de: 'Satellitenkacheln der Basiskarte „Satellite“', en: 'satellite tiles of the Satellite basemap' },
]

export const storageKeys = [
  { key: 'sln_basemap', de: 'gewählte Basiskarte (navy, chart oder satellite)', en: 'chosen basemap (navy, chart or satellite)' },
  { key: 'sln_lang', de: 'gewählte Sprache (Deutsch oder English)', en: 'chosen language (English or German)' },
  { key: 'sln_colour_mode', de: 'gewählter Farbmodus (z. B. Rot-Grün-sicher, hoher Kontrast)', en: 'chosen colour mode (e.g. red-green safe, high contrast)' },
  { key: 'sln_theme', de: 'gewählte Darstellung (hell oder dunkel; ohne Eintrag folgt die Seite der Systemeinstellung)', en: 'chosen theme (light or dark; with no entry the page follows the system setting)' },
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

export const authority = {
  name: 'Berliner Beauftragte für Datenschutz und Informationsfreiheit',
  address: 'Alt-Moabit 59-61, 10555 Berlin',
  href: 'https://www.datenschutz-berlin.de/',
}

export const removalSubject = 'REMOVE <MMSI or IMO>'

function DatenschutzDe() {
  return (
    <PageShell title="Datenschutzerklärung" path="/datenschutz">
      <h1>Datenschutzerklärung</h1>
      <p className="lang">Stand: 16. Dezember 2026. Diese deutsche Fassung ist verbindlich; es gibt eine englische Fassung.</p>

      <h2>1. Verantwortlicher</h2>
      <p>
        {operator.name}, {addressLine}, {operator.country}. E-Mail: <ContactEmail />. Diese Adresse ist auch die Anlaufstelle für
        alle Datenschutzanfragen. Siehe auch das <a href="/impressum">Impressum</a>.
      </p>

      <h2>2. Kurzfassung</h2>
      <ul>
        <li>Es gibt keine Benutzerkonten und keine Registrierung.</li>
        <li>Die Anwendung setzt selbst <strong>keine Cookies</strong>, keine Tracking- oder Werbe-Technik. Sie speichert vier Einstellungen im lokalen Speicher Ihres Browsers, und zwar nur, wenn Sie eine Einstellung ändern (Abschnitt 9).</li>
        <li>Beim Aufruf verarbeiten Cloudflare (Hosting, Proxy, Sicherheit, Reichweitenmessung) und die Anbieter der Kartenkacheln technisch notwendige Verbindungsdaten, vor allem Ihre IP-Adresse (Abschnitte 3 bis 8). Cloudflare setzt ein Sicherheits-Cookie (Abschnitt 4).</li>
        <li>Mein eigener Server speichert keine IP-Adressen und keine User-Agents von Besuchern; Zugriffsprotokolle sind abgeschaltet.</li>
        <li>Schiffsdaten stammen aus öffentlichen AIS-Quellen, nicht von Besuchern. Es werden nur Berufsschiffe verarbeitet (Abschnitt 11).</li>
      </ul>

      <h2>3. Hosting und Auslieferung über Cloudflare</h2>
      <p>
        Die Website wird über Cloudflare Pages ausgeliefert und läuft über Cloudflare Workers und Cloudflare Tunnel (Anbieter: Cloudflare, Inc., 101 Townsend St, San Francisco, CA 94107, USA). Bei jedem Aufruf verarbeitet
        Cloudflare technisch notwendige Daten: IP-Adresse, Datum und Uhrzeit, aufgerufene Adresse (URL), Referrer, Browser- und
        Gerätekennung (User-Agent), übertragene Datenmenge und Statuscode. Das dient der Auslieferung, der Sicherheit
        (Abwehr von Angriffen und automatisiertem Missbrauch) und der Stabilität. Rechtsgrundlage ist Art. 6 Abs. 1 lit. f DSGVO (berechtigtes
        Interesse an einem sicheren und funktionierenden Betrieb). Cloudflare handelt als Auftragsverarbeiter auf Grundlage eines
        Auftragsverarbeitungsvertrags (DPA). Eine Übermittlung von Daten in die USA ist möglich; sie stützt sich auf den EU-US Data
        Privacy Framework, soweit Cloudflare zertifiziert ist, im Übrigen auf Standardvertragsklauseln.
      </p>

      <h2>4. Cookies von Cloudflare</h2>
      <p>Die Anwendung selbst setzt keine Cookies. Cloudflare setzt folgende Cookies:</p>
      <ul>
        <li>
          <code>cf_clearance</code>: Sicherheits-Cookie des Bot-Schutzes. Es schützt die Seite vor automatisiertem Missbrauch und merkt sich,
          dass Ihr Browser eine Prüfung bestanden hat. Laufzeit etwa ein Jahr. Rechtsgrundlage ist Art. 6 Abs. 1 lit. f DSGVO und
          § 25 Abs. 2 Nr. 2 TDDDG (unbedingt erforderlich, um den von Ihnen aufgerufenen Dienst sicher bereitzustellen).
        </li>
      </ul>

      <h2>5. Cloudflare Web Analytics und Fehlerberichte</h2>
      <p>
        <strong>Web Analytics.</strong> Cloudflare misst die Reichweite der Seite mit Cloudflare Web Analytics (Skript <code>static.cloudflareinsights.com</code>,
        Meldungen an <code>cloudflareinsights.com</code>). Es erzeugt aggregierte Statistiken über Seitenaufrufe, Ladezeiten (Web Vitals) und grobe Angaben wie
        Land, Browser und Betriebssystem. Cloudflare verarbeitet dafür Ihre IP-Adresse, um Seitenaufrufe zu zählen. Nach Angaben von Cloudflare arbeitet
        Web Analytics ohne Cookies und ohne lokalen Speicher und verfolgt Besucher nicht seitenübergreifend. Rechtsgrundlage ist Art. 6 Abs. 1 lit. f DSGVO
        (Interesse, Leistung und Nutzung der Seite zu verstehen). Dem können Sie jederzeit widersprechen (Art. 21 DSGVO, Abschnitt 15).
      </p>
      <p>
        <strong>Network Error Logging (NEL).</strong> Wenn das Laden der Seite fehlschlägt, kann Ihr Browser einen Fehlerbericht mit der aufgerufenen URL, der
        Fehlerart und Ihrer IP-Adresse an Cloudflare senden (<code>a.nel.cloudflare.com</code>). Das dient dazu, Ausfälle und Verbindungsprobleme zu erkennen.
        Rechtsgrundlage ist Art. 6 Abs. 1 lit. f DSGVO. Mit Cloudflare besteht der in Abschnitt 3 beschriebene Auftragsverarbeitungsvertrag.
      </p>

      <h2>6. Datenabruf über den eigenen Server (Cloudflare Tunnel)</h2>
      <p>
        Positionen, Häfen und Fahrzeugdetails holt Ihr Browser <em>nicht</em> direkt, sondern über die eigene Adresse dieser Seite
        (<code>/api/…</code> und <code>/ws/live</code>). Ein Cloudflare-Worker leitet nur eine feste Liste lesender Abfragen an meinen
        selbst betriebenen Server weiter, der über einen Cloudflare Tunnel erreichbar ist. Dabei werden nur wenige
        Kopfzeilen weitergegeben, keine Cookies und nicht Ihre IP-Adresse. <strong>Der Server speichert keine IP-Adressen und keine User-Agents
        von Besuchern; Zugriffsprotokolle sind abgeschaltet.</strong> Der Server erhält die Koordinaten des sichtbaren Kartenausschnitts,
        gegebenenfalls die MMSI eines angeklickten Schiffs und Ihre Suchbegriffe, verknüpft sie aber nicht mit Ihnen und speichert sie nicht.
        Bei Ausfall des Servers kann die Seite einen älteren Schnappschuss (<code>latest_snapshot.json</code>) aus einem Cloudflare-R2-Speicher laden.
      </p>

      <h2>7. Kartenkacheln von Drittanbietern</h2>
      <p>
        Die Kartenebenen lädt Ihr Browser <strong>direkt</strong> von den folgenden Anbietern: OpenFreeMap, GEBCO, OpenSeaMap und EOX. Dabei erhalten diese zwangsläufig
        Ihre IP-Adresse, Ihren User-Agent, den Referrer und die Koordinaten der angeforderten Kacheln (also grob den
        betrachteten Kartenausschnitt). Welche Anbieter kontaktiert werden, hängt von Ihrer Auswahl ab. Rechtsgrundlage ist
        Art. 6 Abs. 1 lit. f DSGVO (Darstellung der von Ihnen angeforderten Karte). Einige Anbieter können außerhalb der EU/des EWR sitzen;
        auf deren Verarbeitung habe ich keinen Einfluss, bitte beachten Sie ihre Datenschutzhinweise.
      </p>
      <Hosts lang="de" />
      <p>Weitere Drittanbieter-Ressourcen (Schriftarten-Dienste, CDNs, Werbe- oder Tracking-Dienste) werden nicht eingebunden.</p>

      <h2>8. Zugriffsschutz des Servers</h2>
      <p>
        Der Zugang zu meinem Server ist mit Cloudflare Zero Trust Access gesichert. Dabei prüft Cloudflare ein Dienst-Token, das nur der
        Cloudflare-Worker dieser Seite sendet. Besucher melden sich nirgends an, es wird kein Cookie gesetzt und es werden keine Daten von
        Besuchern für diese Prüfung verarbeitet.
      </p>

      <h2>9. Lokaler Speicher im Browser</h2>
      <p>
        Die Anwendung speichert ausschließlich auf Ihrem Gerät und ohne Übertragung an mich, und nur dann, wenn Sie eine Einstellung ändern:
      </p>
      <Keys lang="de" />
      <p>
        Die Einträge enthalten keine personenbezogenen Daten, werden nur gelesen, um Ihre Einstellungen beim nächsten Besuch
        wiederherzustellen, und sind für die gewünschte Darstellung erforderlich (§ 25 Abs. 2 Nr. 2 TDDDG). Sie können sie jederzeit in
        den Browser-Einstellungen löschen. Die Anwendung legt keine Cookies, keinen Session Storage und keine IndexedDB-Datenbank an.
      </p>

      <h2>10. Bilderkennung</h2>
      <p>
        Die Funktion zur Schiffserkennung per Foto wird auf der öffentlichen Seite <strong>nicht angeboten</strong>. Es werden dort keine Bilder
        hochgeladen oder verarbeitet. Anfragen an die zugehörige Schnittstelle (<code>/api/recognize</code>) weist der Cloudflare-Worker mit „403 Forbidden“ ab,
        ohne sie an meinen Server weiterzuleiten.
      </p>

      <h2>11. Schiffsdaten (AIS)</h2>
      <p>
        Die Karte zeigt AIS-Daten, die Schiffe offen senden (u. a. Name, MMSI, IMO-Nummer, Rufzeichen, Flagge, Abmessungen, Position, Kurs, Geschwindigkeit, Ziel),
        aus öffentlichen Quellen. Die Quellen und ihre Lizenzen stehen auf der Seite <a href="/about#sources">Über {PRODUCT_NAME}</a>.
        Aus den Positionen werden Hafenanläufe, Reisen, Distanzen und Tank-to-Wheel-CO₂-Schätzungen je Schiff abgeleitet.
      </p>
      <ul>
        <li><strong>Nur Berufsschifffahrt:</strong> Es werden nur gewerblich betriebene Schiffe verarbeitet. Sport- und Freizeitboote, Segelschiffe, Militärschiffe und Schiffe mit AIS-Class-B-Transponder werden bereits bei der Aufnahme verworfen und nie gespeichert.</li>
        <li><strong>Speicherdauer:</strong> Rohpositionen werden 30 Tage gespeichert. Bereinigte Positionen (ohne Positionsrauschen) werden höchstens 90 Tage gespeichert. Abgeleitete Datensätze (Liegezeiten, Hafenanläufe und Reisen) werden ohne feste Frist aufbewahrt, Schiffsstammdaten so lange, wie es für den Dienst erforderlich ist. Sie werden gelöscht, wenn sie nicht mehr gebraucht werden oder ein berechtigter Entfernungsantrag vorliegt. Die veröffentlichten Statistiken umfassen Hafenaktivität, Routen, Flottenstruktur, Schiffsstunden und modellierte Emissionen. Jede veröffentlichte Zelle fasst mindestens fünf Schiffe mit jeweils eigener Kennung zusammen. Für die aggregierten Statistiken gilt keine feste Löschfrist.</li>
        <li><strong>Rechtsgrundlage:</strong> Art. 6 Abs. 1 lit. f DSGVO (Information der Öffentlichkeit über den Schiffsverkehr). Ein Personenbezug ist nur mittelbar möglich, etwa über den Eigner oder Kapitän eines Schiffs.</li>
        <li>
          <strong>Entfernung auf Antrag:</strong> Schiffseigner können per E-Mail an <ContactEmail /> mit dem Betreff „{removalSubject}“, der MMSI- oder IMO-Nummer, dem Zeitraum (ab wann oder von–bis) und einem Eigentumsnachweis
          die Entfernung eines Schiffs verlangen; ich setze den Antrag um, wenn er berechtigt ist. Dann werden die Positionen des Schiffs im genannten Zeitraum gelöscht und alle abgeleiteten Datensätze (Hafenanläufe, Liegezeiten, Reisen), die in diesen Zeitraum fallen, bei einem Antrag ohne Zeitraum auch die Stammdaten des Schiffs. Gespeicherte Sicherungsstände werden ebenso bereinigt. Solange der Zeitraum andauert, wird das Schiff bei der Aufnahme gesperrt.
        </li>
        <li>
          <strong>Register der Anträge:</strong> MMSI oder IMO, Zeitraum, Datum, Entscheidung und Begründungskategorie bleiben dauerhaft gespeichert, damit das Schiff nicht wieder aufgenommen wird (Art. 6 Abs. 1 lit. f DSGVO, Nachweis der Umsetzung). Name und Kontaktdaten der antragstellenden Person und der Begründungstext werden nach drei Jahren gelöscht. Kopien von Eigentumsnachweisen speichere ich nicht.
        </li>
      </ul>

      <h2>12. Speicherdauer</h2>
      <p>
        Cloudflare speichert Protokoll- und Analysedaten nach den eigenen Aufbewahrungsfristen. Mein Server legt keine
        Besucherprofile an und speichert keine Besucherdaten. Die Speicherdauer der Schiffsdaten steht in Abschnitt 11. Lokal gespeicherte Einstellungen bleiben bis zur Löschung durch Sie.
      </p>

      <h2>13. Kontaktformular</h2>
      <p>
        Wenn Sie das Kontaktformular (<code>/contact</code>) nutzen, verarbeite ich Ihre E-Mail-Adresse, Ihre Nachricht und, wenn Sie ihn angeben, Ihren Namen, um Ihre Anfrage zu
        beantworten (Art. 6 Abs. 1 lit. b bzw. lit. f DSGVO). Die Seite speichert die Nachricht nicht: Ein Cloudflare-Worker prüft sie und leitet sie über den Cloudflare Email Service
        als E-Mail an mein Postfach weiter. Anfragen lösche ich, sobald sie beantwortet sind und keine Aufbewahrungspflicht besteht. Die Angaben sind freiwillig; Sie können mir auch
        direkt an <ContactEmail /> schreiben. Zum Schutz vor automatisiertem Missbrauch lädt nur die Kontaktseite Cloudflare Turnstile von <code>challenges.cloudflare.com</code>.
        Dabei verarbeitet Cloudflare Ihre IP-Adresse und Merkmale Ihres Browsers, um Menschen von Programmen zu unterscheiden (Art. 6 Abs. 1 lit. f DSGVO). Mit Cloudflare besteht der in
        Abschnitt 3 beschriebene Auftragsverarbeitungsvertrag.
      </p>

      <h2>14. Empfänger</h2>
      <p>
        Empfänger sind Cloudflare als Auftragsverarbeiter (Abschnitte 3 bis 6, 8 und 13) sowie die Kartenanbieter als eigenständige Verantwortliche (Abschnitt 7). Eine Weitergabe zu
        Werbezwecken findet nicht statt.
      </p>

      <h2>15. Ihre Rechte</h2>
      <p>
        Sie haben das Recht auf Auskunft (Art. 15), Berichtigung (Art. 16), Löschung (Art. 17), Einschränkung der Verarbeitung
        (Art. 18), Mitteilung (Art. 19), Datenübertragbarkeit (Art. 20) und Widerspruch (Art. 21 DSGVO), insbesondere gegen Verarbeitungen auf Grundlage von Art. 6 Abs. 1 lit. f DSGVO.
        Wenden Sie sich dazu an <ContactEmail />. Sie haben außerdem das Recht, sich bei einer Aufsichtsbehörde zu beschweren (Art. 77 DSGVO). Zuständig ist für mich:{' '}
        <a href={authority.href}>{authority.name}</a>, {authority.address}. Sie können sich auch an die Behörde an Ihrem Wohnort wenden. Eine automatisierte Entscheidungsfindung
        einschließlich Profiling findet nicht statt. Ich passe diese Erklärung an, wenn sich die Technik der Seite ändert.
      </p>
    </PageShell>
  )
}

function DatenschutzEn() {
  return (
    <PageShell title="Privacy notice" path="/datenschutz">
      <h1>Privacy notice</h1>
        <p className="lang">Courtesy translation. If the two versions differ, the German text applies. Date: 16 December 2026.</p>
        <h3>1. Controller</h3>
        <p>
          {operator.name}, {addressLine}, {operator.countryEn}. Email: <ContactEmail />. The same address handles all privacy requests.
        </p>

        <h3>2. In short</h3>
        <ul>
          <li>No user accounts or registration.</li>
          <li>The application sets <strong>no cookies</strong> of its own and uses no tracking or advertising technology. It keeps four settings in your browser&rsquo;s local storage, only when you change a setting (section 9).</li>
          <li>Cloudflare (hosting, proxy, security, traffic statistics) and the map tile providers process technically necessary connection data, above all your IP address (sections 3 to 8). Cloudflare sets a security cookie (section 4).</li>
          <li>My own server stores no visitor IP addresses or user agents, and access logs are off.</li>
          <li>Ship data comes from public AIS sources, not from visitors. Only commercial vessels are processed (section 11).</li>
        </ul>

        <h3>3. Hosting and delivery through Cloudflare</h3>
        <p>
          The site is served by Cloudflare Pages and runs through Cloudflare Workers and Cloudflare Tunnel (provider: Cloudflare, Inc.,
          101 Townsend St, San Francisco, CA 94107, USA). For each request Cloudflare processes your IP address, date and time, requested URL, referrer, user agent, data volume and status
          code, to deliver the site and keep it secure (defence against attacks and automated abuse) and stable (Art. 6(1)(f) GDPR, legitimate interest). Cloudflare acts as a processor
          under a data processing agreement (DPA). Data may be transferred to the USA; this relies on the EU-US Data Privacy Framework where Cloudflare is certified, and otherwise on
          standard contractual clauses (SCCs).
        </p>

        <h3>4. Cookies set by Cloudflare</h3>
        <p>The application itself sets no cookies. Cloudflare sets:</p>
        <ul>
          <li>
            <code>cf_clearance</code>: a security cookie of the bot protection. It protects the site against automated abuse and remembers that your browser passed a check.
            Lifetime about one year. Legal basis: Art. 6(1)(f) GDPR and § 25(2) no. 2 TDDDG (strictly necessary to provide the service you requested securely).
          </li>
        </ul>

        <h3>5. Cloudflare Web Analytics and error reports</h3>
        <p>
          <strong>Web Analytics.</strong> Cloudflare measures the site&rsquo;s reach with Cloudflare Web Analytics (script <code>static.cloudflareinsights.com</code>, reporting to
          <code> cloudflareinsights.com</code>). It produces aggregated statistics on page views, load performance (web vitals) and coarse details such as country, browser and operating
          system. Cloudflare processes your IP address to count page views. According to Cloudflare, it uses no cookies or local storage and does not track visitors across sites.
          Legal basis: Art. 6(1)(f) GDPR (understanding performance and usage). You may object at any time (Art. 21 GDPR, section 15).
        </p>
        <p>
          <strong>Network Error Logging (NEL).</strong> If loading the page fails, your browser may send an error report with the requested URL, the error type and your IP address to
          Cloudflare (<code>a.nel.cloudflare.com</code>). This helps detect outages and connection problems. Legal basis: Art. 6(1)(f) GDPR. The processing agreement described in
          section 3 applies.
        </p>

        <h3>6. Data from my own server (Cloudflare Tunnel)</h3>
        <p>
          Your browser does not fetch positions, ports or vessel details directly. It asks this site&rsquo;s own address (<code>/api/…</code> and <code>/ws/live</code>);
          a Cloudflare Worker passes only a fixed list of read-only requests on to my self-hosted server, which is reached through a Cloudflare Tunnel.
          Only a few headers are passed on, no cookies and not your IP address. <strong>The server stores no visitor IP addresses or user agents, and access logs are off.</strong> It receives
          the visible map area, the MMSI of a vessel you click and your search terms, but does not link them to you and does not store them. If the server is down, the site can load an older
          snapshot (<code>latest_snapshot.json</code>) from a Cloudflare R2 bucket.
        </p>

        <h3>7. Map tiles from third parties</h3>
        <p>
          Your browser loads the map layers <strong>directly</strong> from OpenFreeMap, GEBCO, OpenSeaMap and EOX, which therefore receive your IP address, user agent,
          referrer and the coordinates of the tiles requested (roughly the area you are viewing). Which providers are contacted depends on your choices
          (Art. 6(1)(f) GDPR). Some may be located outside the EU/EEA and I do not control their processing; please see their own privacy information.
        </p>
        <Hosts lang="en" />
        <p>No font services, CDNs, advertising or tracking services are embedded.</p>

        <h3>8. Access protection of the server</h3>
        <p>
          Access to my server is secured with Cloudflare Zero Trust Access. Cloudflare checks a service token that only this site&rsquo;s Cloudflare Worker sends.
          Visitors do not sign in anywhere, no cookie is set and no visitor data is processed for this check.
        </p>

        <h3>9. Local storage in your browser</h3>
        <p>The application stores only on your device, never sends it to me, and writes only when you change a setting:</p>
        <Keys lang="en" />
        <p>
          These entries contain no personal data, are read only to restore your settings, and are necessary for the display you asked for (§ 25(2) no. 2 TDDDG).
          Delete them in your browser settings at any time. The application creates no cookies, session storage or IndexedDB data.
        </p>

        <h3>10. Image recognition</h3>
        <p>
          Photo-based vessel recognition is <strong>not offered</strong> on the public site. No images are uploaded or processed there. Requests to the matching interface
          (<code>/api/recognize</code>) are rejected by the Cloudflare Worker with &ldquo;403 Forbidden&rdquo; and are not forwarded to my server.
        </p>

        <h3>11. Vessel data (AIS)</h3>
        <p>
          The map shows AIS data that ships broadcast openly (among others name, MMSI, IMO number, call sign, flag, dimensions, position, course, speed, destination) from public sources.
          The sources and their licences are listed under <a href="/about#sources">About</a>. Port calls, voyages, distances and tank-to-wheel CO₂ estimates per vessel are derived from the positions.
        </p>
        <ul>
          <li><strong>Commercial shipping only:</strong> only commercially operated vessels are processed. Leisure craft, sailing vessels, military vessels and vessels with an AIS Class B transponder are dropped at ingestion and never stored.</li>
          <li><strong>Retention:</strong> raw positions are kept for 30 days. Cleaned positions (with drift removed) are kept for at most 90 days. Derived records (stays, port calls and voyages) are kept without a fixed end, and vessel reference data as long as the service needs it. They are deleted when they are no longer needed or a justified removal request applies. Published statistics include port activity, lanes, fleet composition, ship-hours and modelled emissions. Published cells combine at least five vessels with distinct identifiers. Aggregate statistics have no fixed end date.</li>
          <li><strong>Legal basis:</strong> Art. 6(1)(f) GDPR (informing the public about shipping). A link to a person is only indirect, for example through a vessel&rsquo;s owner or master.</li>
          <li>
            <strong>Removal on request:</strong> vessel owners can ask by email to <ContactEmail /> with the subject &ldquo;{removalSubject}&rdquo;, the MMSI or IMO number, the period (since when, or from and to) and proof of ownership; I carry out a justified request. The vessel&rsquo;s positions in the period named are then deleted, together with every derived record (port calls, stays, voyages) that falls in that period, and for a request without a period also the vessel&rsquo;s reference data. Stored backups are cleaned the same way. While the period lasts, the vessel is blocked at ingestion.
          </li>
          <li>
            <strong>Register of requests:</strong> the MMSI or IMO, the period, the date, the decision and the reason category are kept permanently so the vessel is not taken in again (Art. 6(1)(f) GDPR, proof that requests were carried out). The requester&rsquo;s name and contact details and the free-text reason are deleted after three years. I do not keep copies of proof-of-ownership documents.
          </li>
        </ul>

        <h3>12. Retention</h3>
        <p>Cloudflare keeps log and analytics data under its own retention rules. My server creates no visitor profiles and stores no visitor data. Vessel data retention is in section 11. Local settings stay until you delete them.</p>

        <h3>13. Contact form</h3>
        <p>
          If you use the contact form (<code>/contact</code>), I process your email address, your message and, if you give it, your name to answer your request (Art. 6(1)(b) or (f) GDPR). The
          site does not store the message: a Cloudflare Worker checks it and forwards it as an email to my mailbox through Cloudflare Email Service. I delete requests once they are answered and
          no retention duty applies. The details are voluntary; you can also write to me directly at <ContactEmail />. To protect against automated abuse, only the contact page loads Cloudflare
          Turnstile from <code>challenges.cloudflare.com</code>. Cloudflare then processes your IP address and browser characteristics to tell people from programs (Art. 6(1)(f) GDPR). The processing
          agreement described in section 3 applies.
        </p>

        <h3>14. Recipients</h3>
        <p>Recipients are Cloudflare as processor (sections 3 to 6, 8 and 13) and the map providers as independent controllers (section 7). Nothing is passed on for advertising.</p>

        <h3>15. Your rights</h3>
        <p>
          You have the rights of access (Art. 15), rectification (16), erasure (17), restriction (18), notification (19), portability (20) and objection (21 GDPR), in particular against processing
          based on Art. 6(1)(f) GDPR. Contact <ContactEmail />. You may also lodge a complaint with a supervisory authority (Art. 77 GDPR). The one responsible for me is{' '}
          <a href={authority.href}>{authority.name}</a>, {authority.address}. You can also contact the authority where you live. There is no automated decision-making or profiling.
          I will update this notice if the site&rsquo;s technology changes.
        </p>
    </PageShell>
  )
}

export default function Datenschutz() {
  const { lang } = useLang()
  return lang === 'de' ? <DatenschutzDe /> : <DatenschutzEn />
}
