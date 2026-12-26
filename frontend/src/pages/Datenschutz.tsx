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
  { key: 'sln_consent', de: 'Ihre Wahl zur Statistik (Versionsnummer des Hinweistexts und „ja“ oder „nein“), nur wenn Sie im Hinweis eine Wahl treffen (Abschnitt 5)', en: 'your statistics choice (version number of the notice text and “yes” or “no”), only when you make a choice in the notice (section 5)' },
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
      <p className="lang">Stand: 25. Dezember 2026. Diese deutsche Fassung ist verbindlich; es gibt eine englische Fassung.</p>

      <h2>1. Verantwortlicher</h2>
      <p>
        {operator.name}, {addressLine}, {operator.country}. E-Mail: <ContactEmail />. Diese Adresse ist auch die Anlaufstelle für
        alle Datenschutzanfragen. Siehe auch das <a href="/impressum">Impressum</a>.
      </p>

      <h2>2. Kurzfassung</h2>
      <ul>
        <li>Es gibt keine Benutzerkonten und keine Registrierung.</li>
        <li>Die Anwendung setzt selbst <strong>keine Cookies</strong>, keine Tracking- oder Werbe-Technik. Sie speichert fünf Einstellungen im lokalen Speicher Ihres Browsers, und zwar nur, wenn Sie eine Einstellung ändern oder im Statistik-Hinweis eine Wahl treffen (Abschnitt 9).</li>
        <li>Beim Aufruf verarbeiten Cloudflare (Hosting, Proxy, Sicherheit) und die Anbieter der Kartenkacheln technisch notwendige Verbindungsdaten, vor allem Ihre IP-Adresse (Abschnitte 3 bis 8). Cloudflare setzt ein Sicherheits-Cookie (Abschnitt 4).</li>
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
          § 25 Abs. 2 Nr. 2 TDDDG (unbedingt erforderlich, um den von Ihnen aufgerufenen Dienst sicher bereitzustellen); eine Einwilligung ist dafür nicht nötig.
        </li>
      </ul>

      <h2>5. Cloudflare Web Analytics und Fehlerberichte</h2>
      <p>
        <strong>Web Analytics, nur mit Ihrer Einwilligung.</strong> Beim ersten Besuch erscheint am unteren Seitenrand ein Hinweis mit den gleichwertigen Schaltflächen „Akzeptieren“ und „Ablehnen“. Solange Sie nicht „Akzeptieren“ gewählt haben, und nachdem Sie „Ablehnen“ gewählt oder den Hinweis geschlossen haben, lädt Ihr Browser das Messskript nicht und sendet keine Daten an <code>static.cloudflareinsights.com</code> oder <code>cloudflareinsights.com</code>. Impressum und Datenschutzerklärung lassen sich ohne Wahl lesen. Wenn Sie „Akzeptieren“, lädt die Seite das Skript von <code>static.cloudflareinsights.com</code>, und Cloudflare misst als Auftragsverarbeiter die Nutzung der Seite: Es verarbeitet Ihre IP-Adresse (um Seitenaufrufe zu zählen), die aufgerufene Seite, den Referrer, Geräte- und Browsertyp samt Betriebssystem, das Land und Messwerte zur Ladeleistung (Web Vitals) und erzeugt daraus aggregierte Statistiken. Nach Angaben von Cloudflare arbeitet Web Analytics ohne Cookies und verfolgt Besucher nicht seitenübergreifend; die Messdaten gehen an <code>cloudflareinsights.com</code>. Ich sehe nur die aggregierten Zahlen, keine einzelnen Besucher und keine IP-Adressen. Cloudflare speichert die Messdaten nach den eigenen Aufbewahrungsfristen. Anbieter ist Cloudflare, Inc. (USA) als Auftragsverarbeiter; die Übermittlung in die USA stützt sich wie in Abschnitt 3 beschrieben auf den EU-US Data Privacy Framework, soweit Cloudflare zertifiziert ist, im Übrigen auf Standardvertragsklauseln.
      </p>
      <p>
        <strong>Rechtsgrundlage und Widerruf.</strong> Rechtsgrundlage ist Ihre Einwilligung (Art. 6 Abs. 1 lit. a DSGVO und § 25 Abs. 1 TDDDG, weil das Skript auf Ihr Endgerät zugreift). Sie ist freiwillig; die Seite funktioniert ohne sie genauso. Sie können sie jederzeit mit Wirkung für die Zukunft widerrufen oder erteilen: über „Statistik-Einstellungen“ in der Fußzeile und in der Leiste mit den rechtlichen Links jeder Seite<span className="consent-only"> oder hier: <button type="button" className="linkbtn" data-consent-open>Statistik-Einstellungen</button></span>. Ein Widerruf wirkt ab dem nächsten Seitenaufruf, denn ein bereits geladenes Skript bleibt bis dahin in der geöffneten Seite. Die Rechtmäßigkeit der bis zum Widerruf erfolgten Verarbeitung bleibt unberührt. Sendet Ihr Browser das Signal „Nicht verfolgen“ (DNT) oder „Global Privacy Control“, gilt das als Ablehnung: Es erscheint kein Hinweis, und es wird nichts geladen. Ihre Wahl speichert die Seite im lokalen Speicher Ihres Browsers (Schlüssel <code>sln_consent</code>, Abschnitt 9), nicht in einem Cookie. Der Eintrag wird nicht an mich oder Dritte übertragen und ist erforderlich, um Ihre Entscheidung zu beachten (§ 25 Abs. 2 Nr. 2 TDDDG). Ändert sich der Text oder die Verarbeitung, steigt die Versionsnummer, und die Seite fragt neu. Schließen Sie den Hinweis ohne Wahl, gilt das als Ablehnung: Es wird nichts gespeichert und nichts geladen, und der Hinweis erscheint beim nächsten Seitenaufruf wieder. Das Hosting bleibt davon unabhängig: Auch ohne Ihre Zustimmung verarbeitet Cloudflare als Hoster beim Aufruf Server-Logdaten für Auslieferung und Sicherheit (Abschnitte 3 und 4).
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
        Die Anwendung speichert ausschließlich auf Ihrem Gerät und ohne Übertragung an mich, und nur dann, wenn Sie eine Einstellung ändern oder eine Wahl im Statistik-Hinweis treffen:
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

      <h2 id="contact-form">13. Kontaktformular</h2>
      <p>
        Im Kontaktformular (<code>/contact</code>) geben Sie Ihre E-Mail-Adresse, eine Nachricht und freiwillig einen Namen ein. Beim Absenden geht das an eine Cloudflare-Funktion dieser Seite, die es prüft und als eine E-Mail von
        <code>noreply@contact-form.leosforge.xyz</code> an meine Adresse schickt, um Ihre Anfrage zu beantworten (Art. 6 Abs. 1 lit. b bzw. lit. f DSGVO). Die Anwendung speichert nichts: keine Datenbank, keine Datei, kein eigenes Cookie, und die Nachricht wird nicht protokolliert.
        Der Versand läuft über Cloudflare Email Service (Cloudflare, Inc., USA). Cloudflare hält nach den eigenen Angaben für die Zustellung bis zu 31 Tage lang Absender und Empfänger (meine eigenen Adressen), die von Ihnen angegebene Antwortadresse, den Betreff (immer derselbe Text)
        und den Zustellstatus fest, nicht den Inhalt, wenn die E-Mail-Vorschau abgeschaltet ist. Die E-Mail in meinem Postfach lösche ich, sobald die Anfrage erledigt ist, spätestens drei Monate nach dem letzten Kontakt, soweit keine Aufbewahrungspflicht besteht.
        Cloudflare handelt als Auftragsverarbeiter; eine Übermittlung in die USA stützt sich wie in Abschnitt 3 beschrieben auf den EU-US Data Privacy Framework, soweit Cloudflare zertifiziert ist, im Übrigen auf Standardvertragsklauseln. Das Formular ist freiwillig; Sie können mir jederzeit direkt an <ContactEmail /> schreiben.
      </p>
      <p>
        <strong>Spam-Schutz (Cloudflare Turnstile).</strong> Nur die Kontaktseite lädt Cloudflare Turnstile von <code>challenges.cloudflare.com</code>. Cloudflare verarbeitet dabei Ihre IP-Adresse und Merkmale Ihres Browsers, um Menschen von Programmen zu unterscheiden
        (Art. 6 Abs. 1 lit. f DSGVO, Schutz vor automatisiertem Missbrauch). Die Funktion der Seite prüft das Ergebnis bei Cloudflare, ohne Ihre IP-Adresse weiterzugeben; von Turnstile erhalte ich nur das Ergebnis der Prüfung. Dazu gibt es ein verstecktes Feld, das nur Programme ausfüllen.
        Die Prüfung funktioniert nicht ohne JavaScript; schreiben Sie mir dann bitte per E-Mail. Sie können nach Art. 21 DSGVO widersprechen, indem Sie das Formular nicht nutzen.
      </p>

      <h2>14. Empfänger</h2>
      <p>
        Empfänger sind Cloudflare als Auftragsverarbeiter (Abschnitte 3 bis 6, 8 und 13) sowie die Kartenanbieter als eigenständige Verantwortliche (Abschnitt 7). Eine Weitergabe zu
        Werbezwecken findet nicht statt.
      </p>

      <h2>15. Ihre Rechte</h2>
      <p>
        Sie haben das Recht auf Auskunft (Art. 15), Berichtigung (Art. 16), Löschung (Art. 17), Einschränkung der Verarbeitung
        (Art. 18), Mitteilung (Art. 19), Datenübertragbarkeit (Art. 20) und Widerspruch (Art. 21 DSGVO), insbesondere gegen Verarbeitungen auf Grundlage von Art. 6 Abs. 1 lit. f DSGVO. Eine erteilte Einwilligung (Statistik) können Sie jederzeit widerrufen (Art. 7 Abs. 3 DSGVO; Abschnitt 5).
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
        <p className="lang">Courtesy translation. If the two versions differ, the German text applies. Date: 25 December 2026.</p>
        <h3>1. Controller</h3>
        <p>
          {operator.name}, {addressLine}, {operator.countryEn}. Email: <ContactEmail />. The same address handles all privacy requests.
        </p>

        <h3>2. In short</h3>
        <ul>
          <li>No user accounts or registration.</li>
          <li>The application sets <strong>no cookies</strong> of its own and uses no tracking or advertising technology. It keeps five settings in your browser&rsquo;s local storage, only when you change a setting or make a choice in the statistics notice (section 9).</li>
          <li>Cloudflare (hosting, proxy, security) and the map tile providers process technically necessary connection data, above all your IP address (sections 3 to 8). Cloudflare sets a security cookie (section 4).</li>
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
            Lifetime about one year. Legal basis: Art. 6(1)(f) GDPR and § 25(2) no. 2 TDDDG (strictly necessary to provide the service you requested securely); no consent is needed for it.
          </li>
        </ul>

        <h3>5. Cloudflare Web Analytics and error reports</h3>
        <p>
          <strong>Web Analytics, only with your consent.</strong> On your first visit a notice appears at the bottom of the page with equal &ldquo;Accept&rdquo; and &ldquo;Decline&rdquo; buttons. Until you click Accept, and after you click Decline or close the notice, your browser does not load the measuring script and sends no data to <code>static.cloudflareinsights.com</code> or <code>cloudflareinsights.com</code>. The Impressum and this privacy notice can be read without choosing. If you click Accept, the site loads the script from <code>static.cloudflareinsights.com</code>, and Cloudflare, as processor, measures how the site is used: it processes your IP address (to count page views), the page requested, the referrer, device and browser type with operating system, the country and load performance figures (web vitals), and produces aggregated statistics from them. According to Cloudflare, Web Analytics uses no cookies and does not track visitors across sites; the measurements go to <code>cloudflareinsights.com</code>. I see only the aggregated figures, no individual visitors and no IP addresses. Cloudflare keeps the measurement data for its own retention periods. The provider is Cloudflare, Inc. (USA) as processor; the transfer to the USA relies, as described in section 3, on the EU-US Data Privacy Framework where Cloudflare is certified, and otherwise on standard contractual clauses.
        </p>
        <p>
          <strong>Legal basis and withdrawal.</strong> The legal basis is your consent (Art. 6(1)(a) GDPR and § 25(1) TDDDG, because the script accesses your device). It is voluntary; the site works the same without it. You can withdraw or give it at any time with effect for the future: with &ldquo;Statistics settings&rdquo; in the footer and in the legal links of every page<span className="consent-only">, or here: <button type="button" className="linkbtn" data-consent-open>Statistics settings</button></span>. A withdrawal takes effect from the next page load, because a script that is already loaded stays in the open page until then. Processing carried out before the withdrawal remains lawful. If your browser sends Do Not Track or Global Privacy Control, that counts as declining: no notice appears and nothing is loaded. The site stores your choice in your browser&rsquo;s local storage (key <code>sln_consent</code>, section 9), not in a cookie. The entry is not sent to me or to anyone else, and is needed to respect your decision (§ 25(2) no. 2 TDDDG). If the text or the processing changes, the version number rises and the site asks again. If you close the notice without choosing, that counts as declining: nothing is stored or loaded, and the notice appears again on the next page load. Hosting is independent of this: even without your consent to statistics, Cloudflare as host processes server logs when you visit, for delivery and security (sections 3 and 4).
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
        <p>The application stores only on your device, never sends it to me, and writes only when you change a setting or make a choice in the statistics notice:</p>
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

        <h3 id="contact-form">13. Contact form</h3>
        <p>
          In the contact form (<code>/contact</code>) you enter your email address, a message and, optionally, a name. When you send it, it goes to a Cloudflare function of this site, which checks it and sends it as one email from
          <code>noreply@contact-form.leosforge.xyz</code> to my address, to answer your request (Art. 6(1)(b) or (f) GDPR). The application stores nothing: no database, no file, no cookie of its own, and the message is not logged.
          Sending runs through Cloudflare Email Service (Cloudflare, Inc., USA). According to Cloudflare, it keeps for up to 31 days the sender and recipient (my own addresses), the reply address you give, the subject (always the same text) and the delivery status
          for delivery purposes, but not the content when email preview is switched off. I delete the email in my mailbox once the request is dealt with, at the latest three months after the last contact, unless a retention duty applies.
          Cloudflare acts as a processor; a transfer to the USA relies, as described in section 3, on the EU-US Data Privacy Framework where Cloudflare is certified, and otherwise on standard contractual clauses.
          The form is voluntary; you can always write to me directly at <ContactEmail />.
        </p>
        <p>
          <strong>Spam protection (Cloudflare Turnstile).</strong> Only the contact page loads Cloudflare Turnstile from <code>challenges.cloudflare.com</code>. Cloudflare then processes your IP address and characteristics of your browser to tell people from programs
          (Art. 6(1)(f) GDPR, protection against automated abuse). The site&rsquo;s function verifies the result with Cloudflare without passing on your IP address; from Turnstile I receive only the result of the check. There is also a hidden field that only programs fill in.
          The check does not work without JavaScript; please write by email then. You can object under Art. 21 GDPR by not using the form.
        </p>

        <h3>14. Recipients</h3>
        <p>Recipients are Cloudflare as processor (sections 3 to 6, 8 and 13) and the map providers as independent controllers (section 7). Nothing is passed on for advertising.</p>

        <h3>15. Your rights</h3>
        <p>
          You have the rights of access (Art. 15), rectification (16), erasure (17), restriction (18), notification (19), portability (20) and objection (21 GDPR), in particular against processing
          based on Art. 6(1)(f) GDPR. You can withdraw a consent you gave (statistics) at any time (Art. 7(3) GDPR; section 5). Contact <ContactEmail />. You may also lodge a complaint with a supervisory authority (Art. 77 GDPR). The one responsible for me is{' '}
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
