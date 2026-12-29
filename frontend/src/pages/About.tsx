import PageShell from './PageShell'
import { useLang } from '../i18n'
import { PRODUCT_NAME } from '../brand'
import { ContactEmail } from './operator'

/** Data sources shown on the About page. Licence wording follows each provider's own terms. */
export const sources = [
  {
    name: 'Fintraffic / Digitraffic',
    use: 'Live AIS positions in Finnish and surrounding Baltic waters.',
    licence: 'CC BY 4.0. Source: Fintraffic / digitraffic.fi.',
    href: 'https://www.digitraffic.fi/en/terms-of-service/',
  },
  {
    name: 'BarentsWatch / Norwegian Coastal Administration',
    use: 'Live AIS positions in the Norwegian economic zone and around Svalbard and Jan Mayen. The open service leaves out fishing vessels under 15 m and leisure vessels under 45 m.',
    licence: 'Norwegian Licence for Open Government Data (NLOD). Data delivered by BarentsWatch, data owner the Norwegian Coastal Administration.',
    href: 'https://developer.barentswatch.no/docs/AIS/live-ais-api/',
  },
  {
    name: 'Kystverket / BarentsWatch Historic AIS',
    use: 'Historic AIS from 1 December 2026 near Norwegian ports. The data was processed to derive port calls; the raw positions are not stored.',
    licence: 'Norwegian Licence for Open Government Data (NLOD 2.0). Contains data from the Norwegian Coastal Administration (Kystverket), delivered by BarentsWatch. The data was processed to derive port calls.',
    href: 'https://developer.barentswatch.no/docs/AIS/historic-ais-api',
  },
  {
    name: 'Danish Maritime Authority AIS data',
    use: 'Daily AIS files for Danish waters from 1 December 2026. The data was processed to derive port calls; the raw positions are not stored. Class B transponders, leisure craft and military vessels are left out.',
    licence: 'Contains data from the Danish Maritime Authority that is used in accordance with the conditions for the use of Danish public data.',
    href: 'https://www.dma.dk/safety-at-sea/navigational-information/ais-data',
  },
  {
    name: 'Hong Kong Marine Department vessel arrivals and departures',
    use: 'Port calls at Hong Kong from 1 December 2026: actual arrival and departure times of ocean-going vessels, refreshed every 20 minutes. A vessel is matched by IMO number or call sign to a ship we already track; agent names are not stored. A call we detected from AIS takes precedence.',
    licence: 'Source: Marine Department, The Government of the Hong Kong Special Administrative Region, via DATA.GOV.HK. The Government of the HKSAR owns the intellectual property rights in the data. Used under the DATA.GOV.HK Terms and Conditions of Use.',
    href: 'https://data.gov.hk/en-data/dataset/hk-md-mardep-vessel-arrivals-and-departures',
  },
  {
    name: 'Open Waters',
    use: 'AIS positions from a global receiver network, used for selected port approaches outside Finland and Norway. Coverage is uneven.',
    licence: 'Used under the Open Waters API terms and limits.',
    href: 'https://openwaters.io/api/ais/',
  },
  {
    name: 'NGA World Port Index',
    use: 'Port locations and names for the port registry.',
    licence: 'Publication 150 of the U.S. National Geospatial-Intelligence Agency.',
    href: 'https://msi.nga.mil/Publications/WPI',
  },
  {
    name: 'UNECE UN/LOCODE',
    use: 'Standard port and location codes.',
    licence: 'Published by UNECE; see the terms on the UN/LOCODE site.',
    href: 'https://unlocode.unece.org/',
  },
  {
    name: 'EMSA THETIS-MRV',
    use: 'Verified annual CO₂ reports of large ships calling at EU/EEA ports, used to calibrate emission estimates.',
    licence: 'Public annual report of the European Maritime Safety Agency (EMSA).',
    href: 'https://mrv.emsa.europa.eu/#public/emission-report',
  },
  {
    name: 'OpenSanctions',
    use: 'Sanctions flag on vessels. The backend downloads the OpenSanctions maritime vessel list once a day and matches IMO and MMSI numbers. A matching vessel gets a Sanctioned badge in its vessel panel (see What we process and correct), and the names of the sanctions lists it appears on (for example us_ofac_sdn, eu_sanctions_map) are stored with it. No names of people or companies are taken from the dataset.',
    licence: 'CC BY-NC 4.0 (non-commercial). Data from OpenSanctions.org, https://www.opensanctions.org/, licensed CC BY-NC 4.0.',
    href: 'https://www.opensanctions.org/licensing/',
  },
  {
    name: 'OpenFreeMap / OpenStreetMap',
    use: 'Navy and Chart basemaps.',
    licence: '© OpenStreetMap contributors (ODbL). Tiles by OpenFreeMap.',
    href: 'https://openfreemap.org/',
  },
  {
    name: 'GEBCO',
    use: 'Bathymetry (sea depth) shading on the Chart basemap.',
    licence: '© GEBCO. See gebco.net for terms of use.',
    href: 'https://www.gebco.net/',
  },
  {
    name: 'OpenSeaMap',
    use: 'Seamark overlay (buoys, beacons, lights).',
    licence: '© OpenSeaMap contributors.',
    href: 'https://www.openseamap.org/',
  },
  {
    name: 'EOX Sentinel-2 cloudless',
    use: 'Satellite basemap.',
    licence: 'Sentinel-2 cloudless by EOX, CC BY-NC-SA 4.0 (non-commercial, share-alike). Contains modified Copernicus Sentinel data.',
    href: 'https://s2maps.eu/',
  },
  {
    name: 'searoute-py / Eurostat SeaRoute / ORNL',
    use: 'Maritime network for estimating the sea route of a finished leg where AIS positions are missing. Only the estimated route is drawn and measured; the network itself is not published.',
    licence: 'searoute-py by Gent Halili, Apache 2.0. Network based on Oak Ridge National Laboratory CTA Transportation Network Group, Global Shipping Lane Network, World, 2000, enriched by Eurostat SeaRoute (EUPL 1.2) and extended by searoute-py.',
    href: 'https://github.com/genthalili/searoute-py',
  },
  {
    name: 'GSHHG / roaring-landmask',
    use: 'Land checks on direct joins and on every part of an estimated sea route outside listed canals, rivers and straits.',
    licence: 'GSHHG by Wessel and Smith (J. Geophys. Res. 101, 8741-8743, 1996), GNU LGPL 3.0, read through roaring-landmask (MIT).',
    href: 'https://www.soest.hawaii.edu/pwessel/gshhg/',
  },
  {
    name: 'Canal and strait size limits',
    use: 'Closing the Kiel and Corinth canals, the Menai Strait, Suez and Panama to estimated routes of ships too large for them.',
    licence: 'Size limits of the Kiel Canal (WSV: 235 m length, 32.5 m beam, 9.5 m draught), Corinth Canal (Corinth Canal S.A. 2026: 22.5 m beam, 6.5 m draught), Menai Strait (estimated, no published limit: Caernarfon’s accepted size, 75 m and 3.0 m), Suez Canal (Suez Canal Authority: 20.1 m draught) and Panama Canal (Autoridad del Canal de Panamá, Neopanamax locks: 366 m, 51.25 m, 15.2 m).',
    href: 'https://corinthcanal.com/',
  },
  {
    name: 'Kiel Canal line',
    use: 'Route of the Kiel Canal, which the sea-lane network lacks, from the OpenStreetMap canal ways (OSM data as of 2026-12-28).',
    licence: '© OpenStreetMap contributors, ODbL 1.0.',
    href: 'https://www.openstreetmap.org/copyright',
  },
]


/** German wording of the "Used for" column; credit and licence texts stay in the providers' own words. */
const usedForDe: Record<string, string> = {
  'Fintraffic / Digitraffic': 'Live-AIS-Positionen in finnischen und angrenzenden Ostseegewässern.',
  'BarentsWatch / Norwegian Coastal Administration': 'Live-AIS-Positionen in der norwegischen Wirtschaftszone sowie rund um Spitzbergen und Jan Mayen. Der offene Dienst lässt Fischereifahrzeuge unter 15 m und Freizeitfahrzeuge unter 45 m aus.',
  'Kystverket / BarentsWatch Historic AIS': 'Historische AIS-Daten ab dem 1. Dezember 2026 für Häfen in Norwegen. Die Daten wurden verarbeitet, um Hafenanläufe abzuleiten; die Rohpositionen werden nicht gespeichert.',
  'Danish Maritime Authority AIS data': 'Tägliche AIS-Dateien für dänische Gewässer ab dem 1. Dezember 2026. Die Daten wurden verarbeitet, um Hafenanläufe abzuleiten; die Rohpositionen werden nicht gespeichert. Class-B-Transponder, Freizeitfahrzeuge und Militärschiffe sind ausgenommen.',
  'Hong Kong Marine Department vessel arrivals and departures': 'Hafenanläufe in Hongkong ab dem 1. Dezember 2026: tatsächliche Ankunfts- und Abfahrtszeiten von Seeschiffen, alle 20 Minuten aktualisiert. Ein Schiff wird über IMO-Nummer oder Rufzeichen einem Schiff zugeordnet, das wir bereits verfolgen; Namen von Agenturen werden nicht gespeichert. Ein aus AIS erkannter Anlauf hat Vorrang.',
  'Open Waters': 'AIS-Positionen aus einem weltweiten Empfängernetz, genutzt für ausgewählte Hafenzufahrten außerhalb Finnlands und Norwegens. Die Abdeckung ist ungleichmäßig.',
  'NGA World Port Index': 'Hafenstandorte und -namen für das Hafenregister.',
  'UNECE UN/LOCODE': 'Standardisierte Hafen- und Ortscodes.',
  'EMSA THETIS-MRV': 'Verifizierte Jahresberichte zu CO₂-Emissionen großer Schiffe in EU-/EWR-Häfen, genutzt zur Kalibrierung der Emissionsschätzungen.',
  'OpenSanctions': 'Sanktionskennzeichen bei Schiffen. Das Backend lädt einmal täglich die OpenSanctions-Schiffsliste herunter und gleicht IMO- und MMSI-Nummern ab. Ein passendes Schiff erhält im Schiffsfenster ein Sanctioned-Abzeichen (siehe Was wir verarbeiten und korrigieren); die Namen der Sanktionslisten, auf denen es steht (zum Beispiel us_ofac_sdn, eu_sanctions_map), werden mit gespeichert. Namen von Personen oder Unternehmen werden aus dem Datensatz nicht übernommen.',
  'OpenFreeMap / OpenStreetMap': 'Basiskarten Navy und Chart.',
  'GEBCO': 'Bathymetrie (Meerestiefe) als Schattierung der Basiskarte Chart.',
  'OpenSeaMap': 'Seezeichen-Ebene (Tonnen, Baken, Feuer).',
  'EOX Sentinel-2 cloudless': 'Satelliten-Basiskarte.',
  'searoute-py / Eurostat SeaRoute / ORNL': 'Seewegenetz, mit dem der Seeweg einer abgeschlossenen Fahrt geschätzt wird, wo AIS-Positionen fehlen. Nur der geschätzte Weg wird gezeichnet und gemessen; das Netz selbst wird nicht veröffentlicht.',
  'GSHHG / roaring-landmask': 'Landprüfung der direkten Strecke und jedes Teils eines geschätzten Seewegs außerhalb gelisteter Kanäle, Flüsse und Meerengen.',
  'Kiel Canal line': 'Verlauf des Nord-Ostsee-Kanals, der im Seewegenetz fehlt, aus den OpenStreetMap-Wegen des Kanals (OSM-Daten vom 2026-12-28).',
  'Canal and strait size limits': 'Sperrt Nord-Ostsee-Kanal, Kanal von Korinth, Menai Strait, Suez- und Panamakanal für geschätzte Wege von Schiffen, die zu groß dafür sind.',
}
function AboutEn() {
  return (
    <PageShell title="About" path="/about">
      <h1>About {PRODUCT_NAME}</h1>
      <p className="lead">
        {PRODUCT_NAME} shows ships in European waters live, with their port calls and an estimate of how much CO₂ they burn
        on the way. It is free and built on openly published data.
      </p>
      <nav aria-label="On this page" className="toc">
        <a href="#what">What it is</a><a href="#sources">Data sources</a><a href="#coverage">Coverage</a><a href="#processing">What we correct</a>
        <a href="#emissions">CO₂ estimates</a><a href="#updates">Update frequency</a>
        <a href="#navigation">Not for navigation</a><a href="#contact">Contact</a>
      </nav>

      <h2 id="what">What it is</h2>
      <ul>
        <li><strong>Live vessel map.</strong> Ships that broadcast AIS (the automatic identification system), mainly in the Baltic and Norwegian waters, plus selected port approaches elsewhere.</li>
        <li><strong>Port calls.</strong> When a ship arrives at and leaves a port, and how long it stayed.</li>
        <li><strong>Tank-to-wheel CO₂ estimates.</strong> The CO₂ a ship releases from the fuel it burns on board, per hour and per nautical mile. We call this tank-to-wheel (TTW). It does not include fuel production or transport, and it does not split emissions by cargo.</li>
        <li><strong>Vessel recognition</strong> (experimental). A photo-based ship class guess. It is not offered on the public site; it exists only in self-hosted and development setups.</li>
      </ul>
      <p>{PRODUCT_NAME} is built on open data, has no user accounts and shows no advertising.</p>

      <h2 id="sources">Data sources and licences</h2>
      <p>Thank you to the organisations below. Please follow their terms if you reuse what you see here.</p>
      <div className="scroll-x" role="region" aria-label="Data sources" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Source</th><th scope="col">Used for</th><th scope="col">Licence and credit</th></tr></thead>
          <tbody>
            {sources.map(({ name, use, licence, href }) => (
              <tr key={name}>
                <th scope="row"><a href={href}>{name}</a></th>
                <td>{use}</td>
                <td>{licence}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p><strong>Not connected yet:</strong> AISHub, a shared network of AIS receivers, is planned as a future source. No AISHub data is collected, stored or shown today.</p>

      <h2 id="coverage">Coverage and what is left out</h2>
      <ul>
        <li><strong>Start of collection.</strong> Live AIS positions have been stored since 13 December 2026. Port calls derived from the historic Danish and Norwegian files reach back to 1 December 2026. Raw positions are kept for 30 days and cleaned positions for at most 90 days. Derived records (stays, port calls and voyages) are kept without a fixed end. There is no archive of older tracks, so earlier dates are not available here.</li>
        <li><strong>Not ingested.</strong> Leisure and sailing craft (private vessels), military vessels, vessels with Class B transponders, and non-vessel stations (aids to navigation, search and rescue units and similar) are discarded on arrival. They are not stored, shown or counted in port calls or emission figures.</li>
        <li><strong>Ships that go quiet.</strong> Each feed only hears ships within range of its receivers: Digitraffic covers Finnish waters and the surrounding Baltic, BarentsWatch Norwegian coastal waters, and Open Waters only the selected port approaches we request. A ship that sails out of that range, or switches its AIS transponder off, stops reporting, and we cannot tell which of the two happened. Once its last report is more than 3 hours old, the map draws the ship faded at its last known position and without a course vector. After 24 hours it is no longer drawn (after 7 days if it was lying at anchor, berthed or stopped). Search and the vessel panel still find it, with the time it was last seen.</li>
      </ul>

      <h2 id="processing">What we process and correct</h2>
      <p>AIS is a radio broadcast. It contains typing mistakes, faulty GPS fixes and placeholders. This is what we do about it.</p>
      <ul>
        <li><strong>Invalid reports are rejected.</strong> Positions outside the valid range (latitude within ±90°, longitude within ±180°) and AIS &ldquo;not available&rdquo; placeholder values (latitude 91, longitude 181) are discarded.</li>
        <li><strong>Anomaly flags.</strong> A ship that appears to move faster than 50 knots between reports, or jumps more than 50 km in under ten minutes, is flagged in its vessel panel.</li>
        <li><strong>Jumps and jitter in stored tracks.</strong> An offline cleaning job removes isolated single-ping jumps (a position that implies more than 50 knots both to and from its neighbours) and collapses the scatter of a ship lying at a berth or swinging at anchor into one stay with an arrival and departure time. A stay ends when the ship leaves the area it has been lying in, not when it reports speed: a ship swinging round its anchor or shifting along a quay remains in one stay, and the departure time is the first report of the move that took it out. A stay counts as at anchor or berthed by the navigational status most of its reports gave, otherwise by how far the ship swung. The same rules also run live: a ship lying at anchor or at a berth is drawn at the centre of its stay as a ring, and the track in its vessel panel shows the stay as one place, so its distance does not count the swing. The centre is built from the reports below 1 knot. The dot moves again as soon as the ship leaves the stay's area.</li>
        <li><strong>Port matching.</strong> A ship is counted as in port when it stays inside a port&rsquo;s geofence, moving slowly or reported moored, for at least 15 minutes. It leaves port when it moves clearly out of the area at speed. Ships just passing a port are not counted. Ports come from the NGA World Port Index and UN/LOCODE.</li>
        <li><strong>Vessel types and flags.</strong> The category (cargo, tanker, passenger and so on) comes from the AIS ship type, and the flag from the MMSI number&rsquo;s country code.</li>
        <li><strong>Sanctioned badge.</strong> A vessel gets this badge in its vessel panel when its IMO or MMSI number appears on a sanctions list collected by OpenSanctions (for example the US OFAC SDN list or the EU sanctions map). It means only that the vessel is listed. It says nothing about what the vessel is doing now, its cargo or its current owner, and a match can be outdated or wrong, for example when an MMSI number has been reused by another ship. Check the original list before drawing conclusions.</li>
        <li><strong>Ports on the map.</strong> The port registry holds about 14,400 ports from the NGA World Port Index and UN/LOCODE; UN/LOCODE places without coordinates are not included. To keep the map fast, it draws at most 500 ports for the area you are looking at: ports with port calls in the last 30 days first, then larger harbours, then the rest. Zoom in to see smaller ports. Port calls are only detected where there is AIS coverage (mainly Nordic waters and selected port approaches), so most ports elsewhere show no activity.</li>
      </ul>

      <h2 id="emissions">CO₂ estimates and their limits</h2>
      <p>Every estimate shows its basis in the Emissions tab of a vessel.</p>
      <ul>
        <li><strong><code>AIS_PHYSICS</code>.</strong> A model: engine power, speed and fuel use are taken from reference values for the ship class, scaled with ship length and the cube of speed relative to a typical service speed, then converted to CO₂ using 3.151 kg CO₂ per kg of VLSFO. Method 2 estimates auxiliary and boiler demand separately. At EU/EEA and UK berths the port model assumes marine gas oil (3.206 kg CO₂ per kg). See <a href="/analysis#methods">assumptions and ranges</a>.</li>
        <li><strong><code>MRV_CALIBRATED</code>.</strong> If the ship&rsquo;s IMO number appears in the EU THETIS-MRV report, the average CO₂ per nautical mile that its operator reported and a verifier checked is used as the anchor, above 3 knots and adjusted for speed up to 1.5 times service speed. This covers mainly larger ships (over 5,000 gross tonnage) calling at EU/EEA ports, and the report is annual, so it lags behind.</li>
      </ul>
      <p>
        Limits: values are estimates for a single ship at a single moment. They do not know the real engine, load, weather,
        fuel type or cargo. They cover tank-to-wheel only: no fuel supply chain (well-to-tank), no shortest feasible
        port-to-port distance or GLEC distance adjustment, and no allocation to cargo. Do not use them for reporting or compliance. Completed legs can include estimated sea routes.
      </p>
      <h3>Missing positions on completed legs</h3>
      <p>
        Method 5 checks movements of at least 2 km between positions at least one hour apart.
        Clear direct paths remain unchanged. When the line crosses land, we try the shortest route in
        the <a href="https://github.com/genthalili/searoute-py">searoute-py</a> network
        (ORNL and <a href="https://github.com/eurostat/searoute">Eurostat</a>).
        We sample the coast using <a href="https://github.com/gauteh/roaring-landmask">roaring-landmask</a>
        {' '}and GSHHG. Every part of the route, the network’s own edges included, must stay 0.5 km clear of land,
        except inside a listed canal, river, port channel or narrow strait, where the coarse coastline hides the water.
        The full 0.5 km holds along every edge and round every turn; it narrows only on the join to one of the ship’s
        own positions, to the distance from that position, and for a position in a port from 5 km out.
        When an edge fails we try the next shortest route without it; when none is left, the gap is not repaired.
        A position mapped on land inside a known port or terminal connects to the nearest network node.
        The estimated distance includes that river or estuary approach. Other land positions are rejected.
        An estimate is rejected when the ship could not have sailed it in the time between
        the two positions at up to 1.25 times the fastest speed it reported on the leg (at least 15 knots). The
        network lacks the Kiel Canal, so we add it along its OpenStreetMap centre line (© OpenStreetMap contributors).
        The Kiel and Corinth canals are closed to ships whose reported length, beam or draught is larger than their
        published limits, the Menai Strait to ships larger than our estimate (no limit is published).
        A rejected gap keeps the straight-line distance.
        We cannot confirm the ship’s actual course, draught clearance or canal access.
      </p>
      <p>
        Dashes mark estimated routes. The Legs tab shows how much distance was estimated. This distance
        feeds completed-leg CO₂ and analysis totals. Estimates may be high or low. Some gaps lack a
        suitable route or retained positions and remain unrepaired. Live positions and unfinished legs
        never receive estimated points. Real positions always take precedence: an estimate only fills the
        stretch between two real positions, never replaces or overlaps them, and the real track is drawn above
        it. GLEC distance adjustments stay downstream.
      </p>
      <h3>Legs between port calls</h3>
      <p>
        The Legs tab of a vessel lists each leg from one port call to the next, newest first, with the actual departure and
        arrival times in UTC, the time between them, the distance sailed according to AIS, the tank-to-wheel CO₂ of the leg in
        tonnes, its intensity in kg CO₂ per nautical mile (for comparing legs and ships), the basis of the estimate and the AIS
        coverage. Missing positions can cause either underestimates or overestimates. The tab opens as a full table and downloads as
        CSV with unrounded values. Legs start on 1 December 2026; the leg a ship is sailing now shows its destination and ETA
        only as the crew typed them, and its distance and CO₂ follow on arrival.
      </p>
      <p>
        A leg back to the same port is a <strong>round trip</strong>. Some port areas overlap, and a ship lying in the overlap can
        be counted in one port and then the other. A leg between two such ports whose positions never left both port areas is
        a <strong>shift in port</strong>: it is shown under the bigger of the two ports (by harbour size, then by port calls),
        and so are the legs arriving at and leaving that port call. It keeps its own distance, time and CO₂, so totals over
        legs stay complete, and the original port is named next to it. Legs older than the stored positions count as a shift
        when the two port areas overlap and less than half a nautical mile was sailed.
      </p>

      <h2 id="updates">Update frequency</h2>
      <ul>
        <li>The map receives changes about once per second. How often a ship&rsquo;s own position changes depends on its AIS reports: every few seconds when moving, minutes apart when at berth or anchor, and not at all outside receiver range.</li>
        <li>An open vessel panel refreshes every 30 seconds. Its track shows the last 24 hours unless you choose 7 days, 30 days or your own range within the last 30 days; a 7- or 30-day track reloads every minute. The port list reloads when you move the map.</li>
        <li>Reference data (ports) and the EU MRV report are loaded by the operator when new editions appear.</li>
        <li>If the live service is down, the map may show an older snapshot and says so (&ldquo;Snapshot Mode&rdquo;).</li>
      </ul>

      <h2 id="navigation">Not for navigation</h2>
      <p className="warn">
        <strong>{PRODUCT_NAME} must not be used for navigation, collision avoidance, search and rescue or any safety-critical
        decision.</strong> Positions can be late, wrong or missing, and the seamark and chart layers are not official nautical charts.
        Use official charts and onboard equipment. <span lang="de">Nicht zur Navigation geeignet.</span>
      </p>

      <h2 id="contact">Corrections and contact</h2>
      <p>
        Found a wrong port, a misclassified ship, a bad number, or want a vessel&rsquo;s data looked at? Please write
        to <ContactEmail /> with the MMSI or port name and what is wrong, and we will check it. Operator details are in the{' '}
        <a href="/impressum">Impressum</a>; how your data is handled is explained in the <a href="/datenschutz">Datenschutzerklärung</a> (privacy notice).
      </p>
    </PageShell>
  )
}

function AboutDe() {
  return (
    <PageShell title="Über" path="/about">
      <h1>Über {PRODUCT_NAME}</h1>
      <p className="lead">
        {PRODUCT_NAME} zeigt Schiffe in europäischen Gewässern live, mit ihren Hafenanläufen und einer Schätzung, wie viel CO₂ sie unterwegs ausstoßen.
        Der Dienst ist kostenlos und beruht auf offen veröffentlichten Daten.
      </p>
      <nav aria-label="Auf dieser Seite" className="toc">
        <a href="#what">Was es ist</a><a href="#sources">Datenquellen</a><a href="#coverage">Abdeckung</a><a href="#processing">Was wir korrigieren</a>
        <a href="#emissions">CO₂-Schätzungen</a><a href="#updates">Aktualisierung</a>
        <a href="#navigation">Nicht zur Navigation</a><a href="#contact">Kontakt</a>
      </nav>

      <h2 id="what">Was es ist</h2>
      <ul>
        <li><strong>Live-Schiffskarte.</strong> Schiffe, die AIS (das automatische Identifikationssystem) senden, vor allem in der Ostsee und in norwegischen Gewässern, dazu ausgewählte Hafenzufahrten andernorts.</li>
        <li><strong>Hafenanläufe.</strong> Wann ein Schiff einen Hafen anläuft und verlässt und wie lange es blieb.</li>
        <li><strong>Tank-to-Wheel-CO₂-Schätzungen.</strong> Das CO₂, das ein Schiff aus dem an Bord verbrannten Treibstoff freisetzt, pro Stunde und pro Seemeile. Wir nennen das Tank-to-Wheel (TTW). Es enthält weder Herstellung noch Transport des Treibstoffs und verteilt die Emissionen nicht auf die Ladung.</li>
        <li><strong>Schiffserkennung</strong> (experimentell). Eine fotobasierte Schätzung der Schiffsklasse. Sie wird auf der öffentlichen Seite nicht angeboten, sondern nur in selbst betriebenen und Entwicklungsumgebungen.</li>
      </ul>
      <p>{PRODUCT_NAME} beruht auf offenen Daten, hat keine Benutzerkonten und zeigt keine Werbung.</p>

      <h2 id="sources">Datenquellen und Lizenzen</h2>
      <p>Vielen Dank an die unten genannten Organisationen. Bitte beachten Sie deren Bedingungen, wenn Sie das hier Gezeigte weiterverwenden.</p>
      <div className="scroll-x" role="region" aria-label="Datenquellen" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Quelle</th><th scope="col">Verwendet für</th><th scope="col">Lizenz und Quellenangabe (Originaltext)</th></tr></thead>
          <tbody>
            {sources.map(({ name, use, licence, href }) => (
              <tr key={name}>
                <th scope="row"><a href={href}>{name}</a></th>
                <td>{usedForDe[name] ?? use}</td>
                <td>{licence}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p><strong>Noch nicht angebunden:</strong> AISHub, ein gemeinsames Netz von AIS-Empfängern, ist als künftige Quelle geplant. Heute werden keine AISHub-Daten erhoben, gespeichert oder angezeigt.</p>

      <h2 id="coverage">Abdeckung und was ausgelassen wird</h2>
      <ul>
        <li><strong>Beginn der Erfassung.</strong> Live-AIS-Positionen werden seit dem 13. Dezember 2026 gespeichert. Aus den historischen dänischen und norwegischen Dateien abgeleitete Hafenanläufe reichen bis zum 1. Dezember 2026 zurück. Rohpositionen werden 30 Tage aufbewahrt, bereinigte Positionen höchstens 90 Tage. Abgeleitete Datensätze (Liegezeiten, Hafenanläufe und Reisen) werden ohne feste Frist aufbewahrt. Ein Archiv älterer Fahrten gibt es nicht, frühere Zeiträume sind hier daher nicht verfügbar.</li>
        <li><strong>Nicht erfasst.</strong> Freizeit- und Segelfahrzeuge (Privatschiffe), Militärschiffe, Schiffe mit Class-B-Transpondern sowie Nicht-Schiffs-Stationen (Seezeichen, Seenotrettungseinheiten und Ähnliches) werden bei Eingang verworfen. Sie werden weder gespeichert noch angezeigt noch in Hafenanläufen oder Emissionswerten mitgezählt.</li>
        <li><strong>Schiffe, die verstummen.</strong> Jeder Feed hört nur Schiffe in Reichweite seiner Empfänger: Digitraffic deckt finnische Gewässer und die angrenzende Ostsee ab, BarentsWatch die norwegischen Küstengewässer und Open Waters nur die ausgewählten Hafenzufahrten, die wir abfragen. Ein Schiff, das diesen Bereich verlässt oder seinen AIS-Transponder abschaltet, meldet sich nicht mehr, und wir können nicht unterscheiden, was von beidem geschehen ist. Ist die letzte Meldung älter als 3 Stunden, zeigt die Karte das Schiff blass an seiner letzten bekannten Position und ohne Kursvektor. Nach 24 Stunden zeigt sie es nicht mehr (nach 7 Tagen, wenn es vor Anker, am Liegeplatz oder gestoppt lag). Über die Suche und das Schiffsfenster ist es weiterhin zu finden, mit dem Zeitpunkt der letzten Meldung.</li>
      </ul>

      <h2 id="processing">Was wir verarbeiten und korrigieren</h2>
      <p>AIS ist ein Funksignal. Es enthält Tippfehler, fehlerhafte GPS-Positionen und Platzhalter. So gehen wir damit um.</p>
      <ul>
        <li><strong>Ungültige Meldungen werden verworfen.</strong> Positionen außerhalb des gültigen Bereichs (Breite innerhalb ±90°, Länge innerhalb ±180°) und AIS-Platzhalter für &bdquo;nicht verfügbar&ldquo; (Breite 91, Länge 181) werden verworfen.</li>
        <li><strong>Auffälligkeitsmarkierungen.</strong> Ein Schiff, das sich scheinbar schneller als 50 Knoten zwischen zwei Meldungen bewegt oder in unter zehn Minuten mehr als 50 km springt, wird in seinem Schiffsfenster markiert.</li>
        <li><strong>Sprünge und Rauschen in gespeicherten Tracks.</strong> Ein Offline-Bereinigungslauf entfernt vereinzelte Einzelpunkt-Sprünge (eine Position, die zu beiden Nachbarn mehr als 50 Knoten bedeuten würde) und fasst das Streuen eines Schiffs am Liegeplatz oder vor Anker zu einem Aufenthalt mit Ankunfts- und Abfahrtszeit zusammen. Ein Aufenthalt endet, wenn das Schiff den Bereich verlässt, in dem es lag, nicht wenn es Fahrt meldet: Ein Schiff, das um seinen Anker schwojt oder sich an der Kaje verholt, bleibt in einem Aufenthalt, und die Abfahrtszeit ist die erste Meldung der Bewegung, die es hinausführt. Ob ein Aufenthalt als vor Anker oder am Liegeplatz gilt, entscheidet der Navigationsstatus, den die meisten seiner Meldungen angaben, sonst die Weite des Schwojens. Dieselben Regeln laufen auch live: Ein Schiff vor Anker oder am Liegeplatz wird als Ring in der Mitte seines Aufenthalts gezeichnet, und der Track im Schiffsfenster zeigt den Aufenthalt als einen Ort, sodass die Strecke das Schwojen nicht mitzählt. Die Mitte wird aus den Meldungen unter 1 Knoten gebildet. Der Punkt bewegt sich wieder, sobald das Schiff den Bereich des Aufenthalts verlässt.</li>
        <li><strong>Hafenzuordnung.</strong> Ein Schiff gilt als im Hafen, wenn es mindestens 15 Minuten innerhalb des Hafengebiets bleibt und sich langsam bewegt oder als festgemacht gemeldet ist. Es verlässt den Hafen, wenn es sich deutlich und mit Fahrt aus dem Gebiet entfernt. Schiffe, die einen Hafen nur passieren, zählen nicht. Die Häfen stammen aus dem NGA World Port Index und UN/LOCODE.</li>
        <li><strong>Schiffstypen und Flaggen.</strong> Die Kategorie (Fracht, Tanker, Passagier usw.) stammt aus dem AIS-Schiffstyp, die Flagge aus dem Ländercode der MMSI-Nummer.</li>
        <li><strong>Sanctioned-Abzeichen.</strong> Ein Schiff erhält dieses Abzeichen im Schiffsfenster, wenn seine IMO- oder MMSI-Nummer auf einer Sanktionsliste steht, die OpenSanctions sammelt (zum Beispiel die US-OFAC-SDN-Liste oder die EU-Sanktionsübersicht). Es bedeutet nur, dass das Schiff gelistet ist. Es sagt nichts darüber, was das Schiff gerade tut, über seine Ladung oder den heutigen Eigner, und ein Treffer kann veraltet oder falsch sein, etwa wenn eine MMSI-Nummer an ein anderes Schiff vergeben wurde. Prüfen Sie die ursprüngliche Liste, bevor Sie Schlüsse ziehen.</li>
        <li><strong>Häfen auf der Karte.</strong> Das Hafenregister enthält rund 14.400 Häfen aus dem NGA World Port Index und UN/LOCODE; UN/LOCODE-Orte ohne Koordinaten sind nicht enthalten. Damit die Karte schnell bleibt, zeigt sie für den sichtbaren Ausschnitt höchstens 500 Häfen: zuerst Häfen mit Anläufen in den letzten 30 Tagen, dann größere Häfen, dann die übrigen. Kleinere Häfen erscheinen beim Hineinzoomen. Hafenanläufe werden nur erkannt, wo es AIS-Abdeckung gibt (vor allem nordische Gewässer und ausgewählte Hafenzufahrten), daher zeigen die meisten Häfen anderswo keine Aktivität.</li>
      </ul>

      <h2 id="emissions">CO₂-Schätzungen und ihre Grenzen</h2>
      <p>Jede Schätzung zeigt ihre Grundlage im Reiter Emissions eines Schiffs.</p>
      <ul>
        <li><strong><code>AIS_PHYSICS</code>.</strong> Ein Modell: Motorleistung, Geschwindigkeit und Treibstoffverbrauch stammen aus Referenzwerten der Schiffsklasse, skaliert mit der Schiffslänge und der dritten Potenz der Geschwindigkeit relativ zu einer typischen Reisegeschwindigkeit, und werden mit 3,151 kg CO₂ pro kg VLSFO umgerechnet. Methode 2 schätzt Hilfsmotoren und Kessel getrennt. An Liegeplätzen in der EU, im EWR und im Vereinigten Königreich nimmt das Hafenmodell Gasöl an (3,206 kg CO₂ pro kg). Siehe <a href="/analysis#methods">Annahmen und Spannen</a>.</li>
        <li><strong><code>MRV_CALIBRATED</code>.</strong> Steht die IMO-Nummer des Schiffs im EU-THETIS-MRV-Bericht, dient das vom Betreiber gemeldete und von einem Verifizierer geprüfte durchschnittliche CO₂ pro Seemeile als Anker über 3 Knoten und wird bis zur 1,5-fachen Dienstgeschwindigkeit angepasst. Das betrifft vor allem größere Schiffe (über 5.000 Bruttoraumzahl) in EU-/EWR-Häfen; der Bericht erscheint jährlich und hinkt daher hinterher.</li>
      </ul>
      <p>
        Grenzen: Die Werte sind Schätzungen für ein einzelnes Schiff zu einem einzelnen Zeitpunkt. Sie kennen weder den tatsächlichen Motor, die Last, das Wetter,
        die Treibstoffart noch die Ladung. Sie decken nur Tank-to-Wheel ab: keine Treibstoff-Lieferkette (Well-to-Tank), keine kürzeste
        Hafen-zu-Hafen-Distanz oder GLEC-Distanzanpassung und keine Zuordnung zur Ladung. Verwenden Sie sie nicht für Berichte oder Nachweise. Abgeschlossene Fahrten können geschätzte Seewege enthalten.
      </p>
      <h3>Fehlende Positionen auf abgeschlossenen Fahrten</h3>
      <p>
        Methode 5 prüft Bewegungen ab 2 km, wenn zwischen den Positionen mindestens eine Stunde liegt.
        Direkte Wege über Wasser bleiben unverändert. Führt die Linie über Land, prüfen wir den kürzesten Weg im Netz
        von <a href="https://github.com/genthalili/searoute-py">searoute-py</a> (ORNL
        und <a href="https://github.com/eurostat/searoute">Eurostat</a>). Die Küste prüfen wir
        mit <a href="https://github.com/gauteh/roaring-landmask">roaring-landmask</a> und GSHHG. Jeder Teil des Weges, auch die Strecken des Netzes,
        muss 0,5 km Abstand zum Land halten, außer in gelisteten Kanälen, Flüssen, Hafenzufahrten und engen Meerengen, wo die grobe
        Küstenlinie das Wasser verdeckt. Die vollen 0,5 km gelten auf jeder Strecke und an jedem Knick; nur auf dem Anschluss an eine
        echte Position des Schiffs verringern sie sich auf den Abstand zu dieser Position, bei einer Position im Hafen ab 5 km davor. Scheitert eine Strecke, versuchen wir den nächstkürzesten Weg ohne sie; bleibt keiner, wird die Lücke nicht repariert.
        Liegt eine Position laut Karte an Land, verbinden wir sie nur in bekannten Häfen oder Terminals
        mit dem nächsten Netzknoten. Die geschätzte Strecke enthält auch diese Zufahrt.
        Eine Schätzung wird
        verworfen, wenn das Schiff sie in der Zeit zwischen den beiden Positionen nicht hätte fahren können, bei höchstens
        dem 1,25-Fachen der schnellsten auf der Fahrt gemeldeten Geschwindigkeit (mindestens 15 Knoten). Dem Netz fehlt
        der Nord-Ostsee-Kanal; wir ergänzen ihn entlang seiner Mittellinie aus OpenStreetMap (© OpenStreetMap-Mitwirkende).
        Nord-Ostsee-Kanal und Kanal von Korinth sind für Schiffe gesperrt, deren gemeldete Länge, Breite oder Tiefgang über den
        veröffentlichten Grenzen liegt, die Menai Strait für Schiffe über unserer Schätzung (dort ist keine Grenze veröffentlicht).
        Eine verworfene Lücke behält die direkte Strecke. Den tatsächlichen Kurs, den Tiefgang und die Kanalzulassung des Schiffs kennen wir nicht.
      </p>
      <p>
        Gestrichelte Linien zeigen geschätzte Wege. Der Reiter Fahrten zeigt, wie viel Strecke geschätzt wurde. Diese
        Strecke geht in das CO₂ abgeschlossener Fahrten und in die Summen der Analyse ein. Schätzungen können zu hoch oder
        zu niedrig sein. Manche Lücken haben keinen passenden Weg oder keine gespeicherten Positionen mehr und bleiben
        ungeschätzt. Live-Positionen und laufende Fahrten erhalten nie geschätzte Punkte. Echte Positionen haben immer
        Vorrang: Eine Schätzung füllt nur die Strecke zwischen zwei echten Positionen, ersetzt oder überlagert sie nie,
        und die echte Spur wird darüber gezeichnet. GLEC-Distanzanpassungen
        erfolgen nachgelagert, nicht hier.
      </p>
      <h3>Fahrten zwischen Hafenanläufen</h3>
      <p>
        Der Reiter Fahrten eines Schiffs listet jede Fahrt von einem Hafenanlauf zum nächsten, neueste zuerst, mit der
        tatsächlichen Abfahrts- und Ankunftszeit in UTC, der Dauer, der laut AIS gefahrenen Strecke, dem Tank-to-Wheel-CO₂ der
        Fahrt in Tonnen, seiner Intensität in kg CO₂ pro Seemeile (zum Vergleich von Fahrten und Schiffen), der Grundlage der
        Schätzung und der AIS-Abdeckung. Fehlende Positionen können zu Unter- oder Überschätzungen führen. Der Reiter öffnet sich als
        vollständige Tabelle und lässt sich als CSV mit ungerundeten Werten herunterladen. Die Fahrten beginnen am 1. Dezember
        2026; die Fahrt, auf der ein Schiff gerade ist, zeigt Ziel und ETA nur so, wie die Besatzung sie eingegeben hat, und
        Strecke und CO₂ folgen bei Ankunft.
      </p>
      <p>
        Eine Fahrt zurück in denselben Hafen ist eine <strong>Rundfahrt</strong>. Manche Hafengebiete überlappen sich, und ein
        Schiff in der Überlappung kann erst dem einen, dann dem anderen Hafen zugerechnet werden. Eine Fahrt zwischen zwei
        solchen Häfen, deren Positionen beide Hafengebiete nie verlassen, ist ein <strong>Verholen im Hafen</strong>: Sie wird
        unter dem größeren der beiden Häfen gezeigt (nach Hafengröße, dann nach Anläufen), ebenso die Fahrten, die an diesem
        Hafenanlauf ankommen und ihn verlassen. Sie behält ihre eigene Strecke, Dauer und ihr CO₂, sodass Summen über Fahrten
        vollständig bleiben, und der ursprüngliche Hafen wird daneben genannt. Fahrten, die älter sind als die gespeicherten
        Positionen, gelten als Verholen, wenn sich die beiden Hafengebiete überlappen und weniger als eine halbe Seemeile
        gefahren wurde.
      </p>

      <h2 id="updates">Aktualisierung</h2>
      <ul>
        <li>Die Karte erhält etwa einmal pro Sekunde Änderungen. Wie oft sich die Position eines Schiffs ändert, hängt von seinen AIS-Meldungen ab: alle paar Sekunden in Fahrt, im Abstand von Minuten am Liegeplatz oder vor Anker, und gar nicht außerhalb der Empfangsreichweite.</li>
        <li>Ein geöffnetes Schiffsfenster aktualisiert sich alle 30 Sekunden. Sein Track zeigt die letzten 24 Stunden, sofern Sie nicht 7 Tage, 30 Tage oder einen eigenen Zeitraum innerhalb der letzten 30 Tage wählen; ein Track über 7 oder 30 Tage wird jede Minute neu geladen. Die Hafenliste wird neu geladen, wenn Sie die Karte verschieben.</li>
        <li>Referenzdaten (Häfen) und der EU-MRV-Bericht werden vom Betreiber geladen, wenn neue Ausgaben erscheinen.</li>
        <li>Ist der Live-Dienst gestört, zeigt die Karte unter Umständen einen älteren Stand und weist darauf hin (&bdquo;Snapshot Mode&ldquo;).</li>
      </ul>

      <h2 id="navigation">Nicht zur Navigation</h2>
      <p className="warn">
        <strong>{PRODUCT_NAME} darf nicht zur Navigation, Kollisionsvermeidung, Seenotrettung oder für sicherheitsrelevante
        Entscheidungen verwendet werden.</strong> Positionen können verspätet, falsch oder lückenhaft sein, und die Seezeichen- und Seekartenebenen sind keine amtlichen Seekarten.
        Nutzen Sie amtliche Karten und die Ausrüstung an Bord. <span lang="en">Not for navigation.</span>
      </p>

      <h2 id="contact">Korrekturen und Kontakt</h2>
      <p>
        Falscher Hafen, falsch eingeordnetes Schiff, fehlerhafte Zahl, oder sollen wir die Daten eines Schiffs prüfen? Schreiben Sie
        an <ContactEmail /> mit MMSI oder Hafenname und dem Fehler, wir prüfen es. Angaben zum Betreiber stehen im{' '}
        <a href="/impressum">Impressum</a>; wie mit Ihren Daten umgegangen wird, steht in der <a href="/datenschutz">Datenschutzerklärung</a>.
      </p>
    </PageShell>
  )
}

export default function About() {
  const { lang } = useLang()
  return lang === 'de' ? <AboutDe /> : <AboutEn />
}
