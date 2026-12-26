/** Running text of the analysis pages in English and German (short labels go through t()). */

type Copy = {
  lead: string
  allSources: string
  clearedSources: string
  kpiNote: string
  lanesIntro: string
  lanesBusiest: string
  lanesTransit: string
  lanesCo2: string
  portsIntro: string
  portsCalls: string
  portsDwell: string
  portsWaiting: string
  portsMix: string
  fleetIntro: string
  fleetClass: string
  fleetLength: string
  fleetFlag: string
  fleetSpeed: string
  emissionsIntro: string
  emissionsCaveat: string
  emissionsPhases: string
  emissionsClass: string
  emissionsPorts: string
  emissionsIntensity: string
  emissionsTransportWork: string
  daily: string
  coverageIntro: string
  coverageTimeline: string
  timeline: [string, string][]
  retention: (raw: number, cleaned: number) => string
  coverageSources: string
  coverageLegs: string
  coverageMap: string
  tables: Record<string, string>
  methods: [string, string][]
  heatLead: string
  heatHours: string
  heatCo2: string
  heatPositions: string
  heatLanes: string
  heatRules: string
}

const en: Copy = {
  lead: 'Lanes, ports, the ships we see and their estimated tank-to-wheel CO₂, from AIS positions and port records since 1 December 2026. Every figure counts only what our receivers and sources saw; where data is thin is shown under Coverage.',
  allSources: 'Most legs outside Finland and Norway use Open Waters positions received under its personal, non-commercial terms. You may look at these figures; you may not reuse them commercially.',
  clearedSources: 'These figures use only Fintraffic / Digitraffic, BarentsWatch, the Danish Maritime Authority, Kystverket and the Hong Kong Marine Department, whose terms allow commercial reuse with credit. Most of Europe outside the Nordic countries and the rest of the world are therefore missing.',
  kpiNote: 'A leg runs from one port call to the next; moves inside one port and round trips are not counted as legs between ports. CO₂ figures are modelled and shown with their low–high range.',
  lanesIntro: 'Legs between two different main ports, in either direction. Terminals count as their main port (for example Botlek as Rotterdam). A pair needs at least five different ships in the period.',
  lanesBusiest: 'Number of legs between the two ports in the period (by arrival time), both directions.',
  lanesTransit: 'Time from leaving the first port area to entering the next, including any waiting at anchor outside the second port: median (dot) and 10th to 90th percentile (bar).',
  lanesCo2: 'Modelled TTW CO₂ of the legs on each lane. A leg is calibrated on the ship’s 2025 EU MRV report when one exists, otherwise computed from its speed and class (see Methods). Range: ±20 % for calibrated legs, ±40 % for the others. Coverage is the share of hours with at least one position; low coverage means part of the leg is a straight line across a gap.',
  portsIntro: 'A port call is the time a ship spends slow (1 kn or less, or reporting anchored or moored) inside a port’s area for at least 15 minutes, until it leaves the area. Port areas include terminal zones inferred from where ships berth; terminals count as their main port.',
  portsCalls: 'Calls arriving in the period, at the main port and its terminals. Hong Kong calls also come from the Marine Department’s arrival and departure lists.',
  portsDwell: 'Time from arrival to departure of finished calls: median (dot) and 10th to 90th percentile (bar). A call includes moves between berths inside the port.',
  portsWaiting: 'Hours at berth inside the call, from the cleaned berth stays (most positions moored, or under 50 m of swing). A call waited when the same ship lay at anchor for a stay ending at most 6 hours before arrival and within 30 km of the port. Stays exist from 14 December 2026.',
  portsMix: 'Share of each port’s calls by vessel class. The class is inferred from the AIS ship type and dimensions (or the EU MRV ship type); classes with fewer than five ships are folded into "Other".',
  fleetIntro: 'Ships with at least one port call or leg in the period. Leisure and sailing craft, military vessels, Class B transponders and blocked vessels are never collected.',
  fleetClass: 'Distinct ships by vessel class (inferred from AIS ship type and size, or the EU MRV ship type).',
  fleetLength: 'Distinct ships by AIS-reported length.',
  fleetFlag: 'Distinct ships by flag. The flag is derived from the country code in the MMSI (ITU MID table), not from a ship registry, so a ship that changed flag without a new MMSI shows the old one.',
  fleetSpeed: 'Share of under-way hours (above 1 kn) by speed, from the full tracks of Digitraffic and BarentsWatch only: the Open Waters boxes cover port approaches, where ships are slow, and would skew the profile. Each speed bin needs five ships of that class on one day. Shares use the published bins only.',
  emissionsIntro: 'Tank-to-wheel CO₂: the CO₂ from fuel burnt on board, modelled from AIS activity, vessel class and size. Not included: methane, nitrous oxide, black carbon, and emissions from producing the fuel. Every figure is an estimate with a low–high range.',
  emissionsCaveat: 'Berth CO₂ is likely overestimated. Our model puts 17–58% of a ship’s CO₂ at berth across matched ship types, versus 5–12% in published EU MRV figures. We miss time at sea and may overstate boiler use at berth. Our December 2026 sample and the 2025 annual reports cover different periods.',
  emissionsPhases: 'Under way: legs above 3 kn. At anchor: up to 3 kn and not moored, inside legs and inside port calls. At berth: moored, from cleaned berth stays inside port calls (auxiliary engines and boilers) and moored time inside legs. Other time in port: slow time in a port area outside a detected stay, at anchored loads.',
  emissionsClass: 'Modelled CO₂ by vessel class in four panels, one per phase; the line on each bar is the low–high range. In-port CO₂ is modelled for cargo ships, tankers and passenger ships only; tugs, fishing and service craft are not modelled in port.',
  emissionsPorts: 'Modelled CO₂ of auxiliary engines and boilers during calls at each main port (at berth and other time in port), with its range. Shore power and batteries cannot be seen in AIS: where ships plug in (many ferry and cruise berths in Norway, some in other ports), the real value can be close to zero.',
  emissionsIntensity: 'Modelled CO₂ per nautical mile of legs between ports, by class: median (dot) and 10th to 90th percentile (bar). Legs under 1 nm are left out.',
  emissionsTransportWork: 'CO₂ per tonne of cargo and nautical mile as each ship reported it to the EU (THETIS-MRV, annual average of its 2025 voyages to and from EU/EEA ports), for ships seen in the period, by EU MRV ship type. Reported by the companies and verified, not computed by us, and not per leg: we have no cargo data.',
  daily: 'Per UTC day, by arrival. Days with fewer than five ships are left out.',
  coverageIntro: 'We see ships only where our sources receive them. Full tracks exist in Finnish and Norwegian waters (Digitraffic, BarentsWatch). Elsewhere Open Waters covers selected port approaches (about 400 square degrees); open sea between them is mostly not seen. Port calls in Norway and Denmark before 12 December 2026 come from historic AIS; positions were not kept.',
  coverageTimeline: 'Which data exists from when.',
  timeline: [
    ['1 Dec 2026', 'Port calls in Norway and Denmark, derived from historic AIS (Kystverket / BarentsWatch, Danish Maritime Authority); positions not kept'],
    ['3 Dec 2026', 'Hong Kong port calls from the Marine Department’s lists'],
    ['12–13 Dec 2026', 'Live AIS: Finland and the Baltic (Digitraffic), Norway (BarentsWatch), Open Waters port approaches worldwide'],
    ['14 Dec 2026', 'Cleaned tracks; berth and anchor stays; heat map, speed profile and the berth / anchor split of calls'],
    ['2025', 'EU MRV annual reports (THETIS-MRV) used to calibrate emissions'],
  ],
  retention: (raw, cleaned) => `raw positions are kept ${raw} days, cleaned positions ${cleaned} days; port calls, legs and these aggregates have no fixed end. After a ship removal we withdraw heat-map months we can no longer rebuild.`,
  coverageSources: 'Cleaned positions per source in the period (the cleaned track compresses stationary periods).',
  coverageLegs: 'Median share of hours of a leg with at least one position. Legs on Open Waters data have gaps where the ship left the covered port approaches.',
  coverageMap: 'Where we see ships, cell by cell, is on the heat map page.',
  tables: {
    agg_an_lanes: 'lanes', agg_an_ports: 'ports', agg_an_port_classes: 'port classes', agg_an_terminals: 'terminals',
    agg_an_fleet: 'fleet', agg_an_emissions_class: 'emission classes', agg_an_intensity: 'intensity',
    agg_an_mrv_transport_work: 'EU MRV types', agg_an_summary: 'summary',
    agg_an_lane_day: 'lane days', agg_an_port_day: 'port days', agg_an_daily: 'daily series',
  },
  methods: [
    ['Small cells', 'A lane, port, class, flag, speed class or heat-map cell is shown only when at least five different ships make it up; smaller cells are folded into "Other" or left out, and the number left out is shown. A figure that could be worked out from two others (a total minus its classes, or a 1° heat-map cell minus its 0.2° cells) is also withheld when it would describe one to four ships. No figure names or ranks individual ships; per-ship values stay in the vessel panel on the map.'],
    ['CO₂ under way', 'Per pair of positions, method version 4: the phase from speed after the Fourth IMO GHG Study 2020, Table 16 (at most 1 kn and moored: at berth; up to 3 kn: anchored; over 3 and up to 5 kn: manoeuvring; above 5 kn: at sea). Main engine: a representative design power for the class, scaled by length, times (speed / service speed)³ between 2 % and 100 % (class defaults, not engine data). Auxiliary engines and boilers: kW by ship type, size bin and phase from Table 17, the size bin chosen from the AIS length (the study bins by deadweight, TEU, m³ or gross tonnage, which AIS does not carry). Fuel per kWh from Table 19: auxiliary engines 195 g on VLSFO and 185 g on gas oil, boilers 340 g and 320 g. CO₂ per tonne of fuel: 3.151 for VLSFO (IMO EEDI guidelines, light fuel oil), 3.206 for gas oil (Table 21). Above 3 kn, a ship with a 2025 EU MRV report uses its reported CO₂ per nautical mile scaled by (speed / service speed)². We cap that multiplier at 2.25 to limit errors from implausible speeds. Every ship is assumed to burn VLSFO at sea, also inside the North Sea and Baltic emission control areas; LNG carriers, LNG-fuelled and battery ships are modelled on oil and overestimated. Range: ±20 % for calibrated legs, ±40 % for the others.'],
    ['Route repair (method 4)', 'On finished legs we check positions at least one hour and 2 km apart. Clear paths stay unchanged. Rejected gaps keep the straight-line distance and are labelled on the leg. Only a change in distance counts as a repair. We use the shortest available path on the searoute-py sea-lane network (Gent Halili, Apache 2.0; based on the ORNL Global Shipping Lane Network and Eurostat SeaRoute, EUPL 1.2). Land is tested with roaring-landmask and GSHHG (Wessel and Smith 1996, LGPL 3.0). We trust interior network edges and check the connections to both fixes. A land endpoint must lie in a known port or terminal. Its approach to the nearest network node counts as estimated distance; an approach longer than 30 km is rejected. Each position joins the network at the point furthest along the route that it sees over water, so the estimate never runs back over the real track. Real positions always take precedence: an estimate only fills the stretch between two real positions and never replaces or overlaps them, and the map draws the real track above it. An estimate is rejected if it is more than five times the direct line, or implies more than 1.25 times the fastest speed the ship reported on the leg (at least 15 kn); the network has no Kiel Canal, so a canal transit keeps its measured distance instead of being drawn around Skagen. The estimate replaces the gap distance in distance-based CO₂; hourly rates keep the measured hours. Draught, locks, traffic rules, ice and weather are unknown, so an estimate can be too long or too short. Live positions and unfinished legs are never filled in. GLEC distance adjustments are not applied here.'],
    ['CO₂ in port and at berth', 'Hours at berth, at anchor and other slow time inside each port call, from the cleaned stays, times Table 17 auxiliary engine and boiler power for the ship’s class and size, Table 19 fuel per kWh and the CO₂ factor. Gas oil at berth in EU/EEA, UK and Norwegian ports (0.1 % sulphur rule, Directive (EU) 2016/802), VLSFO elsewhere. Calls without stays (before 14 December 2026, Hong Kong list calls) count their whole time at berth loads. Cargo ships, tankers and passenger ships only. This includes the ship’s own cargo pumps (often steam-driven on tankers), its own cranes and the power for reefer containers; it does not include shore cranes, terminal vehicles, trucks or shore power plants, which are not ship emissions. AIS cannot tell loading from unloading, waiting or repairs at a berth, so no separate loading figure is given.'],
    ['Uncertainty', 'Low–high ranges are our judgement, informed by the spread between the IMO study, the EMEP/EEA emission inventory guidebook and the US EPA port inventory guidance: auxiliary power ×0.5 to ×1.5; boilers ×0.5 to ×1.5, for tankers at berth ×0.2 (heating only) to ×1.3 (discharging with steam pumps); time at berth ±10 % with stays and ±30 % without; fuel per kWh and CO₂ factor ±5 %. Shore power is not in the range: where it is used, the true value can be near zero. Ranges of ports and classes are the sums of the ranges of their calls, because the errors are shared, not independent.'],
    ['Change of method', 'Version 4 joins each gap to the sea-lane network where the ship sees the route over water, with a 0.5 km sea margin, instead of at the nearest network node, which could lie behind the ship; every leg repaired under version 3 was recomputed from its unrepaired distance and CO₂, so no estimate counts twice. Version 3 added the route repair above to finished legs inside the retained cleaned tracks (90 days): the distance difference is added and the stored CO₂ multiplied by the ratio of both versions on the same positions; other legs keep version 2. Version 2 replaced version 1 for every stored leg: the same positions were run through both methods and the stored CO₂ multiplied by their ratio; for missing tracks or ratios outside 0.25–4 we used the class median ratio and phase shares, or fleet medians if needed. Version 1 used the heavy fuel oil factor 3.114 for every fuel, the main-engine fuel per kWh for auxiliary engines and boilers, and no anchored phase.'],
    ['Inferred values', 'Vessel class (from AIS type and size, or the EU MRV ship type); flag (from the MMSI); port areas and terminal zones from berth stays; main ports of terminals; moves inside a port; waiting at anchor; size bins from length; whether a call rests only on sources cleared for commercial use (from the sources of the positions around its arrival).'],
    ['Commercial reuse', 'The default view uses only sources cleared for commercial reuse with credit. The all-sources view adds Open Waters personal-tier data: free for non-commercial use with credit, not for commercial use; statistics derived from its volunteer database are offered under the Open Database License (ODbL) 1.0 through this site’s analysis API. This site is non-commercial and carries no advertising.'],
  ],
  heatLead: 'Where ships spend their time and where they emit CO₂, cell by cell, from the cleaned tracks since 14 December 2026. A cell is shown only when at least five different ships passed through it in the period.',
  heatHours: 'Ship-hours: hours ships spent in the cell, moving (time to the next position, at most 30 minutes) or in a stay at berth or anchor.',
  heatCo2: 'Modelled TTW CO₂ in the cell, from speed and class only (no EU MRV calibration, VLSFO everywhere), so it differs slightly from the figures on the analysis page. Range ±40 %.',
  heatPositions: 'Cleaned positions of moving ships in the cell.',
  heatLanes: 'Lanes: straight lines between main ports with at least five ships in the period, wider for more legs. They show which ports are linked, not the route sailed.',
  heatRules: 'Colours: seven steps of cividis, a colour map made for colour-vision deficiency, light for high values; the legend gives each step’s range, every cell shows its values on hover, and numbers show the legend step or the value when there is room. Breaks are rounded quantiles of positive values across the selected period and grid.',
}

const de: Copy = {
  lead: 'Routen, Häfen, die Schiffe, die wir sehen, und ihr geschätztes Tank-to-Wheel-CO₂, aus AIS-Positionen und Hafendaten seit dem 1. Dezember 2026. Jede Zahl zählt nur, was unsere Empfänger und Quellen gesehen haben; wo Daten dünn sind, steht unter Abdeckung.',
  allSources: 'Die meisten Fahrten außerhalb Finnlands und Norwegens beruhen auf Open-Waters-Positionen, die unter den persönlichen, nicht kommerziellen Bedingungen empfangen wurden. Sie dürfen diese Zahlen ansehen, aber nicht kommerziell weiterverwenden.',
  clearedSources: 'Diese Zahlen beruhen nur auf Fintraffic / Digitraffic, BarentsWatch, der dänischen Seefahrtsbehörde, Kystverket und dem Hongkonger Marine Department, deren Bedingungen eine kommerzielle Weiterverwendung mit Quellenangabe erlauben. Der größte Teil Europas außerhalb der nordischen Länder und der Rest der Welt fehlen daher.',
  kpiNote: 'Eine Fahrt reicht von einem Hafenanlauf zum nächsten; Verholungen innerhalb eines Hafens und Rundfahrten zählen nicht als Fahrten zwischen Häfen. CO₂-Zahlen sind modelliert und mit ihrer Spanne angegeben.',
  lanesIntro: 'Fahrten zwischen zwei verschiedenen Haupthäfen, in beide Richtungen. Terminals zählen zu ihrem Haupthafen (etwa Botlek zu Rotterdam). Ein Paar braucht im Zeitraum mindestens fünf verschiedene Schiffe.',
  lanesBusiest: 'Zahl der Fahrten zwischen den beiden Häfen im Zeitraum (nach Ankunftszeit), beide Richtungen.',
  lanesTransit: 'Zeit vom Verlassen des ersten Hafengebiets bis zum Erreichen des nächsten, einschließlich Wartens vor Anker vor dem zweiten Hafen: Median (Punkt) und 10. bis 90. Perzentil (Balken).',
  lanesCo2: 'Modelliertes TTW-CO₂ der Fahrten je Route. Eine Fahrt ist am EU-MRV-Bericht 2025 des Schiffs kalibriert, wenn es einen gibt, sonst aus Geschwindigkeit und Klasse berechnet (siehe Methoden). Spanne: ±20 % für kalibrierte Fahrten, ±40 % für die übrigen. Die Abdeckung ist der Anteil der Stunden mit mindestens einer Position; bei geringer Abdeckung ist ein Teil der Fahrt eine Gerade über eine Lücke.',
  portsIntro: 'Ein Hafenanlauf ist die Zeit, die ein Schiff mindestens 15 Minuten langsam (höchstens 1 kn oder vor Anker bzw. festgemacht gemeldet) im Gebiet eines Hafens verbringt, bis es das Gebiet verlässt. Hafengebiete umfassen Terminalzonen, die aus den Liegeplätzen der Schiffe abgeleitet sind; Terminals zählen zu ihrem Haupthafen.',
  portsCalls: 'Anläufe mit Ankunft im Zeitraum, am Haupthafen und seinen Terminals. Anläufe in Hongkong stammen auch aus den Ankunfts- und Abfahrtslisten des Marine Department.',
  portsDwell: 'Zeit von Ankunft bis Abfahrt abgeschlossener Anläufe: Median (Punkt) und 10. bis 90. Perzentil (Balken). Ein Anlauf umfasst Verholungen zwischen Liegeplätzen im Hafen.',
  portsWaiting: 'Stunden am Liegeplatz innerhalb des Anlaufs, aus den bereinigten Liegezeiten (meist als festgemacht gemeldet oder unter 50 m Schwojen). Ein Anlauf hat gewartet, wenn dasselbe Schiff höchstens 6 Stunden vor der Ankunft und höchstens 30 km vom Hafen vor Anker lag. Liegezeiten gibt es seit dem 14. Dezember 2026.',
  portsMix: 'Anteil der Anläufe je Hafen nach Schiffsklasse. Die Klasse ist aus AIS-Schiffstyp und Abmessungen (oder dem EU-MRV-Schiffstyp) abgeleitet; Klassen mit weniger als fünf Schiffen sind unter „Andere“ zusammengefasst.',
  fleetIntro: 'Schiffe mit mindestens einem Hafenanlauf oder einer Fahrt im Zeitraum. Freizeit- und Segelboote, Militärschiffe, Klasse-B-Transponder und gesperrte Schiffe werden nie erfasst.',
  fleetClass: 'Verschiedene Schiffe nach Schiffsklasse (abgeleitet aus AIS-Schiffstyp und Größe oder dem EU-MRV-Schiffstyp).',
  fleetLength: 'Verschiedene Schiffe nach der in AIS gemeldeten Länge.',
  fleetFlag: 'Verschiedene Schiffe nach Flagge. Die Flagge ist aus dem Ländercode der MMSI (ITU-MID-Tabelle) abgeleitet, nicht aus einem Schiffsregister; ein Schiff, das die Flagge ohne neue MMSI gewechselt hat, zeigt die alte.',
  fleetSpeed: 'Anteil der Fahrtstunden (über 1 kn) nach Geschwindigkeit, nur aus den vollständigen Spuren von Digitraffic und BarentsWatch: Die Open-Waters-Gebiete decken Hafenzufahrten ab, wo Schiffe langsam sind, und würden das Profil verzerren. Je Geschwindigkeitsstufe müssen an einem Tag fünf Schiffe dieser Klasse vorliegen. Die Anteile beziehen sich auf die veröffentlichten Stufen.',
  emissionsIntro: 'Tank-to-Wheel-CO₂: das CO₂ aus dem an Bord verbrannten Kraftstoff, modelliert aus AIS-Aktivität, Schiffsklasse und Größe. Nicht enthalten: Methan, Lachgas, Ruß und die Emissionen der Kraftstoffherstellung. Jede Zahl ist eine Schätzung mit Spanne.',
  emissionsCaveat: 'Die CO₂-Emissionen am Liegeplatz sind wahrscheinlich überschätzt. Unser Modell ordnet je nach vergleichbarem Schiffstyp 17–58 % der CO₂-Emissionen eines Schiffs dem Liegeplatz zu. Veröffentlichte EU-MRV-Zahlen liegen bei 5–12 %. Uns fehlen Fahrzeiten auf See und wir überschätzen möglicherweise den Kesselbetrieb. Die Stichprobe vom Dezember 2026 und die Jahresberichte 2025 decken unterschiedliche Zeiträume ab.',
  emissionsPhases: 'In Fahrt: Fahrten über 3 kn. Vor Anker: bis 3 kn und nicht festgemacht, in Fahrten und in Hafenanläufen. Am Liegeplatz: festgemacht, aus bereinigten Liegezeiten in Hafenanläufen (Hilfsdiesel und Kessel) und festgemachte Zeit in Fahrten. Übrige Hafenzeit: langsame Zeit im Hafengebiet außerhalb einer erkannten Liegezeit, mit den Lasten vor Anker.',
  emissionsClass: 'Modelliertes CO₂ nach Schiffsklasse in vier Feldern, eines je Phase; die Linie auf jedem Balken ist die Spanne. CO₂ im Hafen wird nur für Frachtschiffe, Tanker und Passagierschiffe modelliert; Schlepper, Fischerei- und Dienstfahrzeuge nicht.',
  emissionsPorts: 'Modelliertes CO₂ von Hilfsdieseln und Kesseln während der Anläufe je Haupthafen (am Liegeplatz und übrige Hafenzeit), mit Spanne. Landstrom und Batterien sind in AIS nicht zu sehen: Wo Schiffe Landstrom nutzen (viele Fähr- und Kreuzfahrtliegeplätze in Norwegen, einige in anderen Häfen), kann der wahre Wert nahe null liegen.',
  emissionsIntensity: 'Modelliertes CO₂ je Seemeile der Fahrten zwischen Häfen, nach Klasse: Median (Punkt) und 10. bis 90. Perzentil (Balken). Fahrten unter 1 sm bleiben außen vor.',
  emissionsTransportWork: 'CO₂ je Tonne Ladung und Seemeile, wie jedes Schiff es der EU gemeldet hat (THETIS-MRV, Jahresmittel seiner Fahrten 2025 von und zu EU/EWR-Häfen), für die im Zeitraum gesehenen Schiffe, nach EU-MRV-Schiffstyp. Von den Reedereien gemeldet und verifiziert, nicht von uns berechnet und nicht je Fahrt: Wir haben keine Ladungsdaten.',
  daily: 'Je UTC-Tag, nach Ankunft. Tage mit weniger als fünf Schiffen bleiben außen vor.',
  coverageIntro: 'Wir sehen Schiffe nur dort, wo unsere Quellen sie empfangen. Vollständige Spuren gibt es in finnischen und norwegischen Gewässern (Digitraffic, BarentsWatch). Anderswo deckt Open Waters ausgewählte Hafenzufahrten ab (etwa 400 Quadratgrad); die offene See dazwischen sehen wir meist nicht. Hafenanläufe in Norwegen und Dänemark vor dem 12. Dezember 2026 stammen aus historischem AIS; Positionen wurden nicht gespeichert.',
  coverageTimeline: 'Welche Daten es ab wann gibt.',
  timeline: [
    ['1. Dez. 2026', 'Hafenanläufe in Norwegen und Dänemark, abgeleitet aus historischem AIS (Kystverket / BarentsWatch, dänische Seefahrtsbehörde); Positionen nicht gespeichert'],
    ['3. Dez. 2026', 'Hafenanläufe in Hongkong aus den Listen des Marine Department'],
    ['12.–13. Dez. 2026', 'Live-AIS: Finnland und Ostsee (Digitraffic), Norwegen (BarentsWatch), Open-Waters-Hafenzufahrten weltweit'],
    ['14. Dez. 2026', 'Bereinigte Spuren; Liegezeiten am Liegeplatz und vor Anker; Heatmap, Geschwindigkeitsprofil und die Aufteilung der Anläufe'],
    ['2025', 'EU-MRV-Jahresberichte (THETIS-MRV) zur Kalibrierung der Emissionen'],
  ],
  retention: (raw, cleaned) => `Rohpositionen werden ${raw} Tage gespeichert, bereinigte Positionen ${cleaned} Tage; Hafenanläufe, Fahrten und diese Aggregate haben kein festes Ende. Nach einer Schiffslöschung ziehen wir nicht mehr rekonstruierbare Heatmap-Monate zurück.`,
  coverageSources: 'Bereinigte Positionen je Quelle im Zeitraum (die bereinigte Spur verdichtet Liegezeiten).',
  coverageLegs: 'Median des Anteils der Stunden einer Fahrt mit mindestens einer Position. Fahrten mit Open-Waters-Daten haben Lücken, wo das Schiff die abgedeckten Hafenzufahrten verlassen hat.',
  coverageMap: 'Wo wir Schiffe sehen, Zelle für Zelle, zeigt die Heatmap-Seite.',
  tables: {
    agg_an_lanes: 'Routen', agg_an_ports: 'Häfen', agg_an_port_classes: 'Hafenklassen', agg_an_terminals: 'Terminals',
    agg_an_fleet: 'Flotte', agg_an_emissions_class: 'Emissionsklassen', agg_an_intensity: 'Intensität',
    agg_an_mrv_transport_work: 'EU-MRV-Typen', agg_an_summary: 'Übersicht',
    agg_an_lane_day: 'Routentage', agg_an_port_day: 'Hafentage', agg_an_daily: 'Tagesreihe',
  },
  methods: [
    ['Kleine Zellen', 'Eine Route, ein Hafen, eine Klasse, Flagge, Geschwindigkeitsklasse oder Heatmap-Zelle erscheint nur, wenn mindestens fünf verschiedene Schiffe dazu beitragen; kleinere Zellen sind unter „Andere“ zusammengefasst oder fehlen, und ihre Zahl wird angegeben. Eine Zahl, die sich aus zwei anderen errechnen ließe (eine Summe abzüglich ihrer Klassen oder eine 1°-Heatmap-Zelle abzüglich ihrer 0,2°-Zellen), fehlt ebenfalls, wenn sie ein bis vier Schiffe beschreiben würde. Keine Zahl nennt oder reiht einzelne Schiffe; Werte je Schiff stehen nur im Schiffsfenster der Karte.'],
    ['CO₂ in Fahrt', 'Je Positionspaar, Methodenversion 4: die Phase aus der Geschwindigkeit nach der Vierten IMO-THG-Studie 2020, Tabelle 16 (höchstens 1 kn und festgemacht: am Liegeplatz; bis 3 kn: vor Anker; über 3 bis 5 kn: Manövrieren; über 5 kn: auf See). Hauptmaschine: eine typische Auslegungsleistung der Klasse, nach Länge skaliert, mal (Geschwindigkeit / Dienstgeschwindigkeit)³ zwischen 2 % und 100 % (Klassenwerte, keine Maschinendaten). Hilfsdiesel und Kessel: kW nach Schiffstyp, Größenklasse und Phase aus Tabelle 17, die Größenklasse aus der AIS-Länge (die Studie teilt nach Tragfähigkeit, TEU, m³ oder BRZ ein, die AIS nicht meldet). Kraftstoff je kWh aus Tabelle 19: Hilfsdiesel 195 g mit VLSFO und 185 g mit Gasöl, Kessel 340 g und 320 g. CO₂ je Tonne Kraftstoff: 3,151 für VLSFO (IMO-EEDI-Richtlinien, leichtes Heizöl), 3,206 für Gasöl (Tabelle 21). Über 3 kn nutzt ein Schiff mit EU-MRV-Bericht 2025 sein gemeldetes CO₂ je Seemeile, skaliert mit (Geschwindigkeit / Dienstgeschwindigkeit)². Wegen möglicher Geschwindigkeitsfehler begrenzen wir den Faktor auf 2,25. Für jedes Schiff wird VLSFO auf See angenommen, auch in den Emissions-Überwachungsgebieten von Nord- und Ostsee; LNG-Tanker, LNG-betriebene und Batterieschiffe werden mit Öl modelliert und überschätzt. Spanne: ±20 % für kalibrierte Fahrten, ±40 % für die übrigen.'],
    ['Wegreparatur (Methode 4)', 'Auf abgeschlossenen Fahrten prüfen wir Positionen, die mindestens eine Stunde und 2 km auseinanderliegen. Freie Wege bleiben unverändert. Bei abgelehnten Schätzungen bleibt die direkte Strecke erhalten und die Lücke wird gekennzeichnet. Nur eine geänderte Strecke zählt als Reparatur. Wir nutzen den kürzesten verfügbaren Weg im Seewegenetz von searoute-py (Gent Halili, Apache 2.0; auf Grundlage des ORNL Global Shipping Lane Network und von Eurostat SeaRoute, EUPL 1.2). Land prüfen wir mit roaring-landmask und GSHHG (Wessel und Smith 1996, LGPL 3.0). Wir übernehmen die Strecken im Netz und prüfen die Anschlüsse an beide Positionen. Eine Landposition muss in einem bekannten Hafen oder Terminal liegen. Die Zufahrt zum nächsten Netzknoten zählt zur geschätzten Strecke; eine Zufahrt über 30 km wird verworfen. Jede Position schließt an dem Punkt des Weges an, der am weitesten voraus liegt und über Wasser sichtbar ist, damit die Schätzung nie über die echte Spur zurückläuft. Echte Positionen haben immer Vorrang: Eine Schätzung füllt nur die Strecke zwischen zwei echten Positionen, ersetzt oder überlagert sie nie, und die Karte zeichnet die echte Spur darüber. Eine Schätzung wird verworfen, wenn sie mehr als fünfmal so lang wie die direkte Linie ist oder mehr als das 1,25-Fache der schnellsten auf der Fahrt gemeldeten Geschwindigkeit verlangt (mindestens 15 kn); das Netz kennt den Nord-Ostsee-Kanal nicht, daher behält eine Kanalpassage ihre gemessene Strecke, statt um Skagen gezeichnet zu werden. Die Schätzung ersetzt die Strecke der Lücke im streckenbezogenen CO₂; Stundenwerte behalten die gemessenen Stunden. Tiefgang, Schleusen, Verkehrsregeln, Eis und Wetter sind unbekannt, daher kann eine Schätzung zu lang oder zu kurz sein. Live-Positionen und laufende Fahrten werden nie aufgefüllt. GLEC-Distanzanpassungen werden hier nicht angewandt.'],
    ['CO₂ im Hafen und am Liegeplatz', 'Stunden am Liegeplatz, vor Anker und übrige langsame Zeit in jedem Hafenanlauf, aus den bereinigten Liegezeiten, mal Hilfsdiesel- und Kesselleistung nach Tabelle 17 für Klasse und Größe des Schiffs, Kraftstoff je kWh nach Tabelle 19 und CO₂-Faktor. Gasöl am Liegeplatz in EU/EWR-, britischen und norwegischen Häfen (0,1-%-Schwefelregel, Richtlinie (EU) 2016/802), sonst VLSFO. Anläufe ohne Liegezeiten (vor dem 14. Dezember 2026, Hongkonger Listen) zählen ihre ganze Zeit mit den Lasten am Liegeplatz. Nur Frachtschiffe, Tanker und Passagierschiffe. Enthalten sind die bordeigenen Ladungspumpen (auf Tankern oft dampfgetrieben), bordeigene Kräne und der Strom für Kühlcontainer; nicht enthalten sind Landkräne, Terminalfahrzeuge, Lkw und Landstromerzeugung, die keine Schiffsemissionen sind. AIS kann Laden nicht von Löschen, Warten oder Reparaturen am Liegeplatz unterscheiden; daher gibt es keine eigene Zahl für das Laden.'],
    ['Unsicherheit', 'Die Spannen sind unsere Einschätzung, gestützt auf die Streuung zwischen der IMO-Studie, dem EMEP/EEA-Leitfaden für Emissionsinventare und dem Leitfaden der US-EPA für Hafeninventare: Hilfsdieselleistung ×0,5 bis ×1,5; Kessel ×0,5 bis ×1,5, für Tanker am Liegeplatz ×0,2 (nur Heizen) bis ×1,3 (Löschen mit Dampfpumpen); Liegezeit ±10 % mit Liegezeiten und ±30 % ohne; Kraftstoff je kWh und CO₂-Faktor ±5 %. Landstrom ist nicht in der Spanne: Wo er genutzt wird, kann der wahre Wert nahe null liegen. Spannen von Häfen und Klassen sind die Summen der Spannen ihrer Anläufe, weil die Fehler gemeinsam und nicht unabhängig sind.'],
    ['Methodenwechsel', 'Version 4 schließt jede Lücke dort an das Seewegenetz an, wo das Schiff den Weg über Wasser sieht, mit 0,5 km Abstand zum Land, statt am nächsten Netzknoten, der hinter dem Schiff liegen konnte; jede unter Version 3 reparierte Fahrt wurde aus ihrer unreparierten Strecke und ihrem CO₂ neu berechnet, sodass keine Schätzung doppelt zählt. Version 3 ergänzte die oben beschriebene Wegreparatur für abgeschlossene Fahrten innerhalb der gespeicherten bereinigten Tracks (90 Tage): Die Streckendifferenz wird addiert und das gespeicherte CO₂ mit dem Verhältnis beider Versionen auf denselben Positionen multipliziert; übrige Fahrten behalten Version 2. Version 2 hat Version 1 für jede gespeicherte Fahrt ersetzt: Dieselben Positionen wurden mit beiden Methoden gerechnet und das gespeicherte CO₂ mit ihrem Verhältnis multipliziert; Bei fehlenden Positionen oder Verhältnissen außerhalb 0,25–4 gelten die Mediane der Klasse für Verhältnis und Phasenanteile, ersatzweise die der Flotte. Version 1 nutzte den Schweröl-Faktor 3,114 für jeden Kraftstoff, den Verbrauch je kWh der Hauptmaschine für Hilfsdiesel und Kessel und keine Ankerphase.'],
    ['Abgeleitete Werte', 'Schiffsklasse (aus AIS-Typ und Größe oder dem EU-MRV-Schiffstyp); Flagge (aus der MMSI); Hafengebiete und Terminalzonen aus Liegezeiten; Haupthäfen von Terminals; Verholungen im Hafen; Warten vor Anker; Größenklassen aus der Länge; ob ein Anlauf nur auf kommerziell freigegebenen Quellen beruht (aus den Quellen der Positionen um seine Ankunft).'],
    ['Kommerzielle Weiterverwendung', 'Die Standardansicht nutzt nur Quellen, die eine kommerzielle Weiterverwendung mit Quellenangabe erlauben. Die Ansicht mit allen Quellen ergänzt Open-Waters-Daten der persönlichen Stufe: frei für nicht kommerzielle Nutzung mit Quellenangabe, nicht für kommerzielle Nutzung; aus seiner Freiwilligen-Datenbank abgeleitete Statistiken werden unter der Open Database License (ODbL) 1.0 über die Analyse-API dieser Website angeboten. Diese Website ist nicht kommerziell und zeigt keine Werbung.'],
  ],
  heatLead: 'Wo Schiffe ihre Zeit verbringen und wo sie CO₂ ausstoßen, Zelle für Zelle, aus den bereinigten Spuren seit dem 14. Dezember 2026. Eine Zelle erscheint nur, wenn im Zeitraum mindestens fünf verschiedene Schiffe sie durchfahren haben.',
  heatHours: 'Schiffsstunden: Stunden, die Schiffe in der Zelle verbracht haben, in Fahrt (Zeit bis zur nächsten Position, höchstens 30 Minuten) oder liegend am Liegeplatz oder vor Anker.',
  heatCo2: 'Modelliertes TTW-CO₂ in der Zelle, nur aus Geschwindigkeit und Klasse (ohne EU-MRV-Kalibrierung, überall VLSFO), daher leicht anders als auf der Analyseseite. Spanne ±40 %.',
  heatPositions: 'Bereinigte Positionen fahrender Schiffe in der Zelle.',
  heatLanes: 'Routen: Geraden zwischen Haupthäfen mit mindestens fünf Schiffen im Zeitraum, breiter bei mehr Fahrten. Sie zeigen, welche Häfen verbunden sind, nicht den gefahrenen Weg.',
  heatRules: 'Farben: sieben Stufen von Cividis, einer Farbskala für Farbsehschwächen, hell für hohe Werte; die Legende nennt den Bereich jeder Stufe, jede Zelle zeigt ihre Werte beim Überfahren, und Zahlen zeigen die Stufe oder bei genügend Platz den Wert. Die Grenzen sind gerundete Quantile positiver Werte im gewählten Zeitraum und Raster.',
}

export const copy: Record<'en' | 'de', Copy> = { en, de }
