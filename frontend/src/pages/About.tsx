import PageShell from './PageShell'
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
    use: 'Sanctions flag on vessels. The backend downloads the OpenSanctions maritime vessel list once a day and matches IMO and MMSI numbers. A matching vessel gets a Sanctioned badge and a red outline, and the names of the sanctions lists it appears on (for example us_ofac_sdn, eu_sanctions_map) are stored with it. No names of people or companies are taken from the dataset.',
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
]

export default function About() {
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
        <li><strong>Start of collection.</strong> Live AIS positions have been stored since 13 December 2026. Port calls derived from the historic Danish and Norwegian files reach back to 1 December 2026. Raw positions are kept for 30 days. There is no archive of older tracks, so earlier dates are not available here.</li>
        <li><strong>Not ingested.</strong> Leisure and sailing craft (private vessels), military vessels, vessels with Class B transponders, and non-vessel stations (aids to navigation, search and rescue units and similar) are discarded on arrival. They are not stored, shown or counted in port calls or emission figures.</li>
      </ul>

      <h2 id="processing">What we process and correct</h2>
      <p>AIS is a radio broadcast. It contains typing mistakes, faulty GPS fixes and placeholders. This is what we do about it.</p>
      <ul>
        <li><strong>Invalid reports are rejected.</strong> Positions outside the valid range (latitude within ±90°, longitude within ±180°) and AIS &ldquo;not available&rdquo; placeholder values (latitude 91, longitude 181) are discarded.</li>
        <li><strong>Anomaly flags.</strong> A ship that appears to move faster than 50 knots between reports, or jumps more than 50 km in under ten minutes, is flagged in its vessel panel.</li>
        <li><strong>Jumps and jitter in stored tracks.</strong> An offline cleaning job removes isolated single-ping jumps (a position that implies more than 50 knots both to and from its neighbours) and collapses the scatter of a ship lying at a berth or swinging at anchor into one stay with an arrival and departure time. This job has been built and tested but is not yet applied to the live map, so you may still see jitter there.</li>
        <li><strong>Port matching.</strong> A ship is counted as in port when it stays inside a port&rsquo;s geofence, moving slowly or reported moored, for at least 15 minutes. It leaves port when it moves clearly out of the area at speed. Ships just passing a port are not counted. Ports come from the NGA World Port Index and UN/LOCODE.</li>
        <li><strong>Vessel types and flags.</strong> The category (cargo, tanker, passenger and so on) comes from the AIS ship type, and the flag from the MMSI number&rsquo;s country code.</li>
      </ul>

      <h2 id="emissions">CO₂ estimates and their limits</h2>
      <p>Every estimate shows its basis in the Emissions tab of a vessel.</p>
      <ul>
        <li><strong><code>AIS_PHYSICS</code>.</strong> A model: engine power, speed and fuel use are taken from reference values for the ship class, scaled with ship length and the cube of speed relative to a typical service speed, then converted to CO₂ with a fixed emission factor for marine fuel oil (3.114 kg CO₂ per kg of fuel). It is a plausible order of magnitude, not a measurement.</li>
        <li><strong><code>MRV_CALIBRATED</code>.</strong> If the ship&rsquo;s IMO number appears in the EU THETIS-MRV report, the average CO₂ per nautical mile that its operator reported and a verifier checked is used as the anchor, and adjusted for the current speed. This covers mainly larger ships (over 5,000 gross tonnage) calling at EU/EEA ports, and the report is annual, so it lags behind.</li>
      </ul>
      <p>
        Limits: values are estimates for a single ship at a single moment. They do not know the real engine, load, weather,
        fuel type or cargo. They cover tank-to-wheel only: no fuel supply chain (well-to-tank), no shortest-route distance
        and no allocation to cargo. Do not use them for reporting or compliance. Distances along a voyage are the sums of
        the sailed AIS legs and are only as complete as the AIS coverage.
      </p>

      <h2 id="updates">Update frequency</h2>
      <ul>
        <li>The map receives changes about once per second. How often a ship&rsquo;s own position changes depends on its AIS reports: every few seconds when moving, minutes apart when at berth or anchor, and not at all outside receiver range.</li>
        <li>An open vessel panel refreshes every 30 seconds. The port list reloads when you move the map.</li>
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
