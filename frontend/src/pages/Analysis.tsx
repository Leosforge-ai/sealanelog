import { useCallback, useState, type ReactNode } from 'react'
import * as Plot from '@observablehq/plot'
import PageShell from './PageShell'
import { PRODUCT_NAME } from '../brand'
import { useLang, useT } from '../i18n'
import {
  analysisUrl, useAnalysis, type Coverage, type Daily, type Emissions, type Fleet, type Lanes, type Meta,
  type Methods, type Ports, type Row, type Summary, type Variant,
} from '../analysis/api'
import { axis, Badge, DataTable, Figure, PlotChart } from '../analysis/Figure'
import {
  classLabel, flagLabel, formatDay, formatHours, formatNumber, formatRange, formatShare, formatTonnes, type Lang,
} from '../analysis/format'
import { BAR, CIVIDIS, GRID, INK, MUTED, SURFACE, inkOn } from '../analysis/palette'
import { copy } from '../analysis/copy'
import { useTheme } from '../hooks/useTheme'

const num = (row: Row, key: string) => (typeof row[key] === 'number' ? (row[key] as number) : null)
const labelMargin = (labels: string[]) => Math.min(230, 12 + 6.6 * Math.max(4, ...labels.map((label) => label.length)))

/** Horizontal bars with the value printed at each bar's end. */
function bars(rows: { label: string; value: number }[], format: (value: number) => string, unit: string) {
  return () => ({
    marginLeft: labelMargin(rows.map((row) => row.label)),
    marginRight: 70,
    height: 28 + rows.length * 24,
    x: { grid: true, label: unit, ...axis },
    y: { label: null, domain: rows.map((row) => row.label), ...axis },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.barX(rows, { y: 'label', x: 'value', fill: BAR, rx: 3, insetTop: 3, insetBottom: 3, tip: { fill: SURFACE } }),
      Plot.text(rows, { y: 'label', x: 'value', text: (row: { value: number }) => format(row.value), dx: 5, textAnchor: 'start', fill: INK }),
      Plot.ruleX([0], { stroke: MUTED }),
    ],
  }) as Plot.PlotOptions
}

/** A dot at the central value on a bar from low to high, labelled with the central value. */
function ranges(rows: { label: string; low: number | null; mid: number | null; high: number | null }[],
  format: (value: number) => string, unit: string) {
  const data = rows.filter((row) => row.mid !== null)
  return () => ({
    marginLeft: labelMargin(data.map((row) => row.label)),
    marginRight: 70,
    height: 28 + data.length * 26,
    x: { grid: true, label: unit, ...axis },
    y: { label: null, domain: data.map((row) => row.label), ...axis },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.ruleY(data, { y: 'label', x1: 'low', x2: 'high', stroke: BAR, strokeOpacity: 0.55, strokeWidth: 6, strokeLinecap: 'round' }),
      Plot.dot(data, { y: 'label', x: 'mid', fill: BAR, r: 5, stroke: SURFACE, strokeWidth: 2, tip: { fill: SURFACE } }),
      Plot.text(data, { y: 'label', x: 'high', text: (row: { mid: number }) => format(row.mid), dx: 8, textAnchor: 'start', fill: INK }),
    ],
  }) as Plot.PlotOptions
}

/** Bars with a low-high whisker in ink. */
function barsWithBand(rows: { label: string; low: number; mid: number; high: number }[], format: (value: number) => string, unit: string) {
  return () => ({
    marginLeft: labelMargin(rows.map((row) => row.label)),
    marginRight: 80,
    height: 28 + rows.length * 26,
    x: { grid: true, label: unit, ...axis },
    y: { label: null, domain: rows.map((row) => row.label), ...axis },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.barX(rows, { y: 'label', x: 'mid', fill: BAR, rx: 3, insetTop: 4, insetBottom: 4, tip: { fill: SURFACE } }),
      Plot.ruleY(rows, { y: 'label', x1: 'low', x2: 'high', stroke: INK, strokeWidth: 1.5 }),
      Plot.tickX(rows, { y: 'label', x: 'low', stroke: INK, insetTop: 8, insetBottom: 8 }),
      Plot.tickX(rows, { y: 'label', x: 'high', stroke: INK, insetTop: 8, insetBottom: 8 }),
      Plot.text(rows, { y: 'label', x: 'high', text: (row: { mid: number }) => format(row.mid), dx: 6, textAnchor: 'start', fill: INK }),
      Plot.ruleX([0], { stroke: MUTED }),
    ],
  }) as Plot.PlotOptions
}

function Kpi({ value, label, extra }: { value: string; label: string; extra?: ReactNode }) {
  return <div className="an-kpi"><b>{value}</b><span>{label}{extra}</span></div>
}

function SourceLine({ names, refresh, extra }: { names: string[]; refresh?: boolean; extra?: ReactNode }) {
  const t = useT()
  return (
    <>
      {t('Source')}: {names.join(', ')}.{refresh !== false && <> {t('Complete UTC days. Checked every 6 hours.')}</>}{extra && <> {extra}</>}
    </>
  )
}

export default function Analysis() {
  useTheme() // the charts read the chart palette; this re-renders the page when the theme changes
  const t = useT()
  const { lang } = useLang() as { lang: Lang }
  const text = copy[lang]
  const meta = useAnalysis<Meta>(analysisUrl('meta'))
  const [windowId, setWindowId] = useState('30d')
  const [chosenVariant, setVariant] = useState<Variant | null>(null)
  const variant: Variant = chosenVariant ?? meta.data?.default_variant ?? 'cleared'
  const [selectedClass, setSelectedClass] = useState('')
  const params = { window: windowId, variant, class: selectedClass || undefined }
  const ready = Boolean(meta.data)
  const summary = useAnalysis<Summary>(ready ? analysisUrl('summary', params) : null)
  const lanes = useAnalysis<Lanes>(ready ? analysisUrl('lanes', { ...params, limit: 15 }) : null)
  const ports = useAnalysis<Ports>(ready ? analysisUrl('ports', { ...params, limit: 20 }) : null)
  const fleet = useAnalysis<Fleet>(ready ? analysisUrl('fleet', params) : null)
  const emissions = useAnalysis<Emissions>(ready ? analysisUrl('emissions', params) : null)
  const daily = useAnalysis<Daily>(ready ? analysisUrl('daily', params) : null)
  const coverage = useAnalysis<Coverage>(ready ? analysisUrl('coverage', { window: windowId, variant }) : null)
  const methods = useAnalysis<Methods>(ready ? analysisUrl('methods') : null)
  const f = useCallback((value: number) => formatNumber(value, lang), [lang])
  const tonnes = useCallback((value: number) => formatTonnes(value, lang), [lang])
  const s = summary.data?.summary

  const windowLabel = (id: string) => (id === '7d' ? t('Last 7 days') : id === '30d' ? t('Last 30 days')
    : id === 'all' ? t('Everything since 1 December 2026') : formatMonth(id, lang))

  const laneRows = (lanes.data?.lanes ?? []).map((lane) => ({
    ...lane, label: `${lane.a_name} – ${lane.b_name}`,
  }))
  const portRows = ports.data?.ports ?? []
  const classRows = fleet.data?.class ?? []
  const profiles = fleet.data?.speed_profile ?? []
  const byClass = emissions.data?.by_class ?? []
  const intensity = emissions.data?.intensity ?? []

  if (meta.error) {
    return (
      <PageShell title={t('Analysis')} path="/analysis" wide>
        <h1>{t('Shipping analysis')}</h1>
        <p className="warn">{meta.error === 'not_built' ? t('The analysis is being built. Please come back in a few hours.')
          : t('The analysis could not be loaded.')}</p>
      </PageShell>
    )
  }

  return (
    <PageShell title={t('Analysis')} path="/analysis" wide>
      <h1>{t('Shipping analysis')}</h1>
      <p className="lead">{text.lead}</p>
      <p>Completed-leg distances and TTW CO₂ totals include estimated sea routes where AIS positions were missing. <a href="#methods">How routes are repaired</a></p>
      <nav aria-label={t('On this page')} className="toc">
        <a href="#lanes">{t('Lanes')}</a><a href="#ports">{t('Ports')}</a><a href="#fleet">{t('Fleet')}</a>
        <a href="#emissions">{t('Emissions')}</a><a href="#coverage">{t('Coverage')}</a>
        <a href="#methods">{t('Methods and sources')}</a><a href="/analysis/heatmap">{t('Heat map and lane map')}</a>
      </nav>

      <div className="an-filters" role="group" aria-label={t('Filters')}>
        <label>{t('Period')}
          <select value={windowId} onChange={(event) => { setWindowId(event.target.value); setSelectedClass('') }}>
            {(meta.data?.windows ?? [{ id: '30d' }]).map((w) => <option key={w.id} value={w.id}>{windowLabel(w.id)}</option>)}
          </select>
        </label>
        {(meta.data?.variants.length ?? 0) > 1 && (
          <label>{t('Sources')}
            <select value={variant} onChange={(event) => { setVariant(event.target.value as Variant); setSelectedClass('') }}>
              <option value="cleared">{t('Cleared for commercial use only')}</option>
              <option value="all">{t('All sources (includes non-commercial data)')}</option>
            </select>
          </label>
        )}
        <label>{t('Vessel class')}
          <select value={selectedClass} onChange={(event) => setSelectedClass(event.target.value)}>
            <option value="">{t('All classes')}</option>
            {(fleet.data?.available_classes ?? (selectedClass ? [selectedClass] : [])).map((key) => <option key={key} value={key}>{classLabel(key, lang)}</option>)}
          </select>
        </label>
      </div>
      {[summary, lanes, ports, fleet, emissions, coverage, daily, methods].some((item) => item.error) &&
        <p className="warn">{t('The analysis could not be loaded.')}</p>}

      {variant === 'all' ? (
        <div className="an-banner" role="note">
          <b>{t('Includes data not cleared for commercial use.')}</b> {text.allSources}
          {summary.data?.licence_notice && <> {summary.data.licence_notice}</>}
        </div>
      ) : (
        <div className="an-banner an-banner-cleared" role="note">
          <b>{t('Sources cleared for commercial use only.')}</b> {text.clearedSources}
        </div>
      )}

      {summary.data && !s && <p className="an-empty">{t('No cell with at least five ships in this period.')}</p>}
      {s && <div className="an-kpis" aria-live="polite">
        <Kpi value={f(num(s ?? {}, 'legs') ?? NaN)} label={t('legs between two different ports')} />
        <Kpi value={f(num(s ?? {}, 'calls') ?? NaN)} label={t('port calls')} />
        <Kpi value={f(num(s ?? {}, 'ships') ?? NaN)} label={t('ships with a call or a leg')} />
        <Kpi value={f(num(s ?? {}, 'ports') ?? NaN)} label={t('ports with calls')} />
        <Kpi value={tonnes(num(s ?? {}, 'sea_t') ?? NaN)} label={t('CO₂ under way, legs we saw')}
          extra={<><Badge kind="modelled" /><small>{formatRange(null, num(s ?? {}, 'sea_t_low'), num(s ?? {}, 'sea_t_high'), lang).replace(/^–\s*/, '')}</small></>} />
        <Kpi value={tonnes((num(s ?? {}, 'berth_t') ?? 0) + (num(s ?? {}, 'leg_berthed_t') ?? 0))}
          label={t('CO₂ at berth')}
          extra={<><Badge kind="modelled" /><small>{formatRange(null, (num(s ?? {}, 'berth_t_low') ?? 0) + (num(s ?? {}, 'leg_berthed_t_low') ?? 0),
            (num(s ?? {}, 'berth_t_high') ?? 0) + (num(s ?? {}, 'leg_berthed_t_high') ?? 0), lang).replace(/^–\s*/, '')}</small></>} />
      </div>}
      {s && <p className="notice">{text.emissionsCaveat}</p>}
      <p className="an-note">{text.kpiNote}</p>

      {/* LANES */}
      <section id="lanes">
        <h2>{t('Lanes')}</h2>
        <p>{text.lanesIntro}</p>
        <div className="an-grid">
          <Figure title={t('Busiest port pairs')} definition={text.lanesBusiest}
            empty={laneRows.length === 0}
            chart={<PlotChart label={t('Busiest port pairs')} make={bars(
              laneRows.map((lane) => ({ label: lane.label, value: lane.legs })), f, t('legs'))} />}
            table={<DataTable caption={t('Busiest port pairs')} rows={laneRows} columns={[
              { key: 'l', label: t('Lane'), value: (r) => r.label },
              { key: 'n', label: t('Legs'), value: (r) => f(r.legs), numeric: true },
              { key: 's', label: t('Ships'), value: (r) => f(r.ships), numeric: true },
              { key: 'd', label: t('Direction'), value: (r) => `${f(num(r, 'legs_a_to_b') ?? 0)} / ${f(r.legs - (num(r, 'legs_a_to_b') ?? 0))}`, numeric: true },
            ]} />}
            source={<SourceLine names={['AIS (Digitraffic, BarentsWatch' + (variant === 'all' ? ', Open Waters' : '') + ')', 'NGA WPI', 'UN/LOCODE']} />} />
          <Figure title={t('Time between ports')} definition={text.lanesTransit}
            empty={laneRows.length === 0}
            chart={<PlotChart label={t('Time between ports')} make={ranges(
              laneRows.slice(0, 10).map((lane) => ({ label: lane.label, low: num(lane, 'h_p10'), mid: num(lane, 'h_p50'), high: num(lane, 'h_p90') })),
              (value) => formatHours(value, lang), t('hours'))} />}
            table={<DataTable caption={t('Time between ports')} rows={laneRows} columns={[
              { key: 'l', label: t('Lane'), value: (r) => r.label },
              { key: 'p10', label: t('10th percentile'), value: (r) => formatHours(num(r, 'h_p10'), lang), numeric: true },
              { key: 'p50', label: t('Median'), value: (r) => formatHours(num(r, 'h_p50'), lang), numeric: true },
              { key: 'p90', label: t('90th percentile'), value: (r) => formatHours(num(r, 'h_p90'), lang), numeric: true },
              { key: 'speed', label: t('Mean speed (kn)'), value: (r) => f(num(r, 'mean_knots') ?? NaN), numeric: true },
              { key: 'nm', label: t('Median distance (nm)'), value: (r) => f(num(r, 'nm_median') ?? NaN), numeric: true },
            ]} />}
            source={<SourceLine names={['AIS']} />} />
          <Figure title={t('CO₂ per lane')} badges={<Badge kind="modelled" />} definition={text.lanesCo2}
            empty={laneRows.length === 0}
            table={<DataTable caption={t('CO₂ per lane')} rows={laneRows} columns={[
              { key: 'l', label: t('Lane'), value: (r) => r.label },
              { key: 'm', label: t('Median per leg'), value: (r) => tonnes(num(r, 't_median') ?? NaN), numeric: true },
              { key: 'sum', label: t('All legs (low–high)'), value: (r) => formatRange(num(r, 't_sum'), num(r, 't_sum_low'), num(r, 't_sum_high'), lang), numeric: true },
              { key: 'kn', label: t('kg CO₂ per nm'), value: (r) => f(num(r, 'kg_per_nm_median') ?? NaN), numeric: true },
              { key: 'mrv', label: t('EU MRV calibrated'), value: (r) => formatShare(num(r, 'mrv_share'), lang), numeric: true },
              { key: 'cov', label: t('AIS coverage'), value: (r) => formatShare(num(r, 'coverage_median'), lang), numeric: true },
            ]} />}
            source={<SourceLine names={['AIS', 'EMSA THETIS-MRV', 'Fourth IMO GHG Study 2020']} />} />
        </div>
        <TrafficDays kind="lanes" params={params} lang={lang}
          choices={laneRows.map((r) => ({ id: r.lane_a + '/' + r.lane_b, name: r.label }))} />
      </section>

      {/* PORTS */}
      <section id="ports">
        <h2>{t('Ports')}</h2>
        <p>{text.portsIntro}</p>
        <div className="an-grid">
          <Figure title={t('Port calls by main port')} definition={text.portsCalls} empty={portRows.length === 0}
            chart={<PlotChart label={t('Port calls by main port')} make={bars(
              portRows.map((port) => ({ label: port.name, value: port.calls })), f, t('calls'))} />}
            table={<DataTable caption={t('Port calls by main port')} rows={portRows} columns={[
              { key: 'p', label: t('Port'), value: (r) => `${r.name} (${r.country_code})` },
              { key: 'c', label: t('Calls'), value: (r) => f(r.calls), numeric: true },
              { key: 's', label: t('Ships'), value: (r) => f(r.ships), numeric: true },
              { key: 't', label: t('Terminals'), value: (r) => r.terminal_list.map((x) => `${x.name} (${f(x.calls)}${x.link === 'inferred' ? ', ' + t('inferred') : ''})`).join(', ') || '–' },
            ]} />}
            source={<SourceLine names={['AIS', 'Hong Kong Marine Department (DATA.GOV.HK)', 'NGA WPI', 'UN/LOCODE']} />} />
          <Figure title={t('Time in port')} definition={text.portsDwell} empty={portRows.length === 0}
            chart={<PlotChart label={t('Time in port')} make={ranges(
              portRows.map((port) => ({ label: port.name, low: num(port, 'dwell_p10'), mid: num(port, 'dwell_p50'), high: num(port, 'dwell_p90') })),
              (value) => formatHours(value, lang), t('hours'))} />}
            table={<DataTable caption={t('Time in port')} rows={portRows} columns={[
              { key: 'p', label: t('Port'), value: (r) => r.name },
              { key: 'p10', label: t('10th percentile'), value: (r) => formatHours(num(r, 'dwell_p10'), lang), numeric: true },
              { key: 'p50', label: t('Median'), value: (r) => formatHours(num(r, 'dwell_p50'), lang), numeric: true },
              { key: 'p90', label: t('90th percentile'), value: (r) => formatHours(num(r, 'dwell_p90'), lang), numeric: true },
            ]} />}
            source={<SourceLine names={['AIS', 'Hong Kong Marine Department']} />} />
          <Figure title={t('At berth and waiting at anchor')} badges={<Badge kind="inferred" />} definition={text.portsWaiting}
            empty={portRows.length === 0}
            table={<DataTable caption={t('At berth and waiting at anchor')} rows={portRows} columns={[
              { key: 'p', label: t('Port'), value: (r) => r.name },
              { key: 'b', label: t('Median hours at berth'), value: (r) => formatHours(num(r, 'berth_h_median'), lang), numeric: true },
              { key: 'w', label: t('Calls that waited'), value: (r) => formatShare(num(r, 'waiting_share'), lang), numeric: true },
              { key: 'wh', label: t('Median wait, if any'), value: (r) => formatHours(num(r, 'waiting_h_median'), lang), numeric: true },
              { key: 'sb', label: t('Calls with stays'), value: (r) => formatShare(num(r, 'stays_basis_share'), lang), numeric: true },
            ]} />}
            source={<SourceLine names={['AIS (cleaned stays since 14 December 2026)']} />} />
          <Figure title={t('Ship mix per port')} badges={<Badge kind="inferred" />} definition={text.portsMix}
            empty={portRows.length === 0}
            chart={<PlotChart label={t('Ship mix per port')} make={mixTable(portRows.slice(0, 10), lang)} />}
            table={<DataTable caption={t('Ship mix per port')} rows={portRows} columns={[
              { key: 'p', label: t('Port'), value: (r) => r.name },
              { key: 'm', label: t('Calls by class'), value: (r) => r.classes.map((c) => `${classLabel(c.vessel_class, lang)} ${formatShare(c.calls / r.calls, lang)}`).join(', ') },
            ]} />}
            source={<SourceLine names={['AIS static data']} />} />
        </div>
        <TrafficDays kind="ports" params={params} lang={lang}
          choices={portRows.map((r) => ({ id: r.main_port_id, name: r.name }))} />
      </section>

      {/* FLEET */}
      <section id="fleet">
        <h2>{t('Fleet')}</h2>
        <p>{text.fleetIntro}</p>
        <div className="an-grid">
          <Figure title={t('Ships by class')} badges={<Badge kind="inferred" />} definition={text.fleetClass}
            chart={<PlotChart label={t('Ships by class')} make={bars(classRows.map((row) => ({
              label: classLabel(row.key, lang), value: row.ships })), f, t('ships'))} />}
            table={<DataTable caption={t('Ships by class')} rows={classRows} columns={[
              { key: 'k', label: t('Class'), value: (r) => classLabel(r.key, lang) },
              { key: 's', label: t('Ships'), value: (r) => f(r.ships), numeric: true }]} />}
            source={<SourceLine names={['AIS static data', 'EMSA THETIS-MRV ship type']} />} />
          <Figure title={t('Length')} definition={text.fleetLength}
            chart={<PlotChart label={t('Length')} make={bars(sortBands(fleet.data?.length_band ?? []).map((row) => ({
              label: row.key === 'unknown' ? t('unknown') : row.key, value: row.ships })), f, t('ships'))} />}
            table={<DataTable caption={t('Length')} rows={sortBands(fleet.data?.length_band ?? [])} columns={[
              { key: 'k', label: t('Length'), value: (r) => r.key }, { key: 's', label: t('Ships'), value: (r) => f(r.ships), numeric: true }]} />}
            source={<SourceLine names={['AIS static data']} />} />
          <Figure title={t('Flag')} badges={<Badge kind="inferred" />} definition={text.fleetFlag}
            chart={<PlotChart label={t('Flag')} make={bars((fleet.data?.flag ?? []).slice(0, 15).map((row) => ({
              label: flagLabel(row.key, lang), value: row.ships })), f, t('ships'))} />}
            table={<DataTable caption={t('Flag')} rows={fleet.data?.flag ?? []} columns={[
              { key: 'k', label: t('Flag'), value: (r) => flagLabel(r.key, lang) }, { key: 's', label: t('Ships'), value: (r) => f(r.ships), numeric: true }]} />}
            source={<SourceLine names={['ITU MID table']} />} />
          <Figure title={t('Speed under way')} definition={text.fleetSpeed} empty={profiles.length === 0}
            chart={<PlotChart label={t('Speed under way')} make={speedProfile(profiles, lang, t('share of hours'))} />}
            table={<DataTable caption={t('Speed under way')} rows={profiles.flatMap((p) => p.bins.map((b) => ({ ...b, c: p.vessel_class })))} columns={[
              { key: 'c', label: t('Class'), value: (r) => classLabel(r.c, lang) },
              { key: 'k', label: t('Knots'), value: (r) => r.knots === 25 ? '≥25' : `${r.knots}–${r.knots + 1}`, numeric: true },
              { key: 'h', label: t('Hours'), value: (r) => f(r.hours), numeric: true }]} />}
            source={<SourceLine names={['Fintraffic / Digitraffic', 'BarentsWatch']} />} />
        </div>
      </section>

      {/* EMISSIONS */}
      <section id="emissions">
        <h2>{t('Estimated emissions (tank-to-wheel CO₂)')}</h2>
        <p>{text.emissionsIntro}</p>
        <p className="notice">{text.emissionsCaveat}</p>
        <div className="an-grid">
          <Figure title={t('Where CO₂ is emitted')} badges={<Badge kind="modelled" />} definition={text.emissionsPhases}
            chart={<PlotChart label={t('Where CO₂ is emitted')} make={barsWithBand(phaseRows(s, t), tonnes, t('tonnes CO₂'))} />}
            table={<DataTable caption={t('Where CO₂ is emitted')} rows={phaseRows(s, t)} columns={[
              { key: 'l', label: t('Phase'), value: (r) => r.label },
              { key: 'v', label: t('Central (low–high)'), value: (r) => formatRange(r.mid, r.low, r.high, lang), numeric: true }]} />}
            source={<SourceLine names={['AIS', 'EMSA THETIS-MRV', 'Fourth IMO GHG Study 2020']} />} />
          <Figure title={t('CO₂ by vessel class')} badges={<Badge kind="modelled" />} definition={text.emissionsClass} empty={!byClass.length}
            chart={<PlotChart label={t('CO₂ by vessel class')} make={classPhases(byClass, lang, t)} />}
            table={<DataTable caption={t('CO₂ by vessel class')} rows={byClass} columns={[
              { key: 'c', label: t('Class'), value: (r) => classLabel(String(r.vessel_class), lang) },
              { key: 'sea', label: t('Under way'), value: (r) => formatRange(num(r, 'sea_t'), num(r, 'sea_t_low'), num(r, 'sea_t_high'), lang), numeric: true },
              { key: 'a', label: t('At anchor'), value: (r) => formatRange(num(r, 'anchored_t'), num(r, 'anchored_t_low'), num(r, 'anchored_t_high'), lang), numeric: true },
              { key: 'b', label: t('At berth'), value: (r) => formatRange(num(r, 'berth_t'), num(r, 'berth_t_low'), num(r, 'berth_t_high'), lang), numeric: true },
              { key: 'o', label: t('Other time in port'), value: (r) => formatRange(num(r, 'port_other_t'), num(r, 'port_other_t_low'), num(r, 'port_other_t_high'), lang), numeric: true },
              { key: 'm', label: t('EU MRV calibrated'), value: (r) => formatShare(num(r, 'mrv_share'), lang), numeric: true }]} />}
            source={<SourceLine names={['AIS', 'EMSA THETIS-MRV', 'Fourth IMO GHG Study 2020']} />} />
          <Figure title={t('CO₂ in port by port')} badges={<Badge kind="modelled" />} definition={text.emissionsPorts}
            chart={<PlotChart label={t('CO₂ in port by port')} make={barsWithBand((emissions.data?.ports_in_port_co2 ?? []).slice(0, 15)
              .filter((r) => num(r, 'berth_t') !== null).map((r) => ({
                label: String(r.name), mid: (num(r, 'berth_t') ?? 0) + (num(r, 'port_other_t') ?? 0),
                low: (num(r, 'berth_t_low') ?? 0) + (num(r, 'port_other_t_low') ?? 0),
                high: (num(r, 'berth_t_high') ?? 0) + (num(r, 'port_other_t_high') ?? 0) })), tonnes, t('tonnes CO₂'))} />}
            table={<DataTable caption={t('CO₂ in port by port')} rows={emissions.data?.ports_in_port_co2 ?? []} columns={[
              { key: 'p', label: t('Port'), value: (r) => String(r.name) },
              { key: 'b', label: t('At berth'), value: (r) => formatRange(num(r, 'berth_t'), num(r, 'berth_t_low'), num(r, 'berth_t_high'), lang), numeric: true },
              { key: 'o', label: t('Other time in port'), value: (r) => formatRange(num(r, 'port_other_t'), num(r, 'port_other_t_low'), num(r, 'port_other_t_high'), lang), numeric: true },
              { key: 'w', label: t('Waiting at anchor outside'), value: (r) => formatRange(num(r, 'waiting_t'), num(r, 'waiting_t_low'), num(r, 'waiting_t_high'), lang), numeric: true },
              { key: 's', label: t('Calls with stays'), value: (r) => formatShare(num(r, 'stays_basis_share'), lang), numeric: true }]} />}
            source={<SourceLine names={['AIS', 'Fourth IMO GHG Study 2020']} />} />
          <Figure title={t('CO₂ per nautical mile by class')} badges={<Badge kind="modelled" />} definition={text.emissionsIntensity} empty={!intensity.length}
            chart={<PlotChart label={t('CO₂ per nautical mile by class')} make={ranges(intensity.map((r) => ({
              label: classLabel(String(r.vessel_class), lang), low: num(r, 'kg_nm_p10'), mid: num(r, 'kg_nm_p50'), high: num(r, 'kg_nm_p90') })),
              f, t('kg CO₂ per nm'))} />}
            table={<DataTable caption={t('CO₂ per nautical mile by class')} rows={intensity} columns={[
              { key: 'c', label: t('Class'), value: (r) => classLabel(String(r.vessel_class), lang) },
              { key: 'n', label: t('Legs'), value: (r) => f(num(r, 'legs') ?? NaN), numeric: true },
              { key: 'p10', label: t('10th percentile'), value: (r) => f(num(r, 'kg_nm_p10') ?? NaN), numeric: true },
              { key: 'p50', label: t('Median'), value: (r) => f(num(r, 'kg_nm_p50') ?? NaN), numeric: true },
              { key: 'p90', label: t('90th percentile'), value: (r) => f(num(r, 'kg_nm_p90') ?? NaN), numeric: true }]} />}
            source={<SourceLine names={['AIS', 'EMSA THETIS-MRV', 'Fourth IMO GHG Study 2020']} />} />
          <Figure title={t('CO₂ per tonne-nautical mile, as reported to the EU')} badges={<Badge kind="reported" />} definition={text.emissionsTransportWork}
            chart={<PlotChart label={t('CO₂ per tonne-nautical mile, as reported to the EU')} make={ranges((emissions.data?.mrv_transport_work ?? []).map((r) => ({
              label: String(r.mrv_ship_type), low: num(r, 'g_p10'), mid: num(r, 'g_p50'), high: num(r, 'g_p90') })),
              f, t('g CO₂ per tonne-nm'))} />}
            table={<DataTable caption={t('CO₂ per tonne-nautical mile, as reported to the EU')} rows={emissions.data?.mrv_transport_work ?? []} columns={[
              { key: 't', label: t('EU MRV ship type'), value: (r) => String(r.mrv_ship_type) },
              { key: 's', label: t('Ships'), value: (r) => f(num(r, 'ships') ?? NaN), numeric: true },
              { key: 'p50', label: t('Median'), value: (r) => f(num(r, 'g_p50') ?? NaN), numeric: true },
              { key: 'y', label: t('Reporting year'), value: (r) => String(r.reporting_year ?? '–') }]} />}
            source={<SourceLine names={['EMSA THETIS-MRV']} refresh={false} />} />
        </div>
      </section>

      {/* DAILY */}
      <section id="daily">
        <h2>{t('Day by day')}</h2>
        <div className="an-grid">
          {(['calls', 'legs', 'ships'] as const).map((key) => (
            <Figure key={key} title={key === 'calls' ? t('Port calls per day') : key === 'legs' ? t('Legs per day') : t('Ships per day')}
              definition={text.daily}
              chart={<PlotChart label={key} make={dailyChart(daily.data?.days ?? [], key, lang)} />}
              table={<DataTable caption={key} rows={daily.data?.days ?? []} columns={[
                { key: 'd', label: t('Day (UTC)'), value: (r) => formatDay(String(r.day), lang) },
                { key: 'v', label: t('Count'), value: (r) => f(num(r, key) ?? NaN), numeric: true }]} />}
              source={<SourceLine names={['AIS', 'Hong Kong Marine Department']} />} />
          ))}
        </div>
      </section>

      {/* COVERAGE */}
      <section id="coverage">
        <h2>{t('Coverage: where data is thin')}</h2>
        <p>{text.coverageIntro}</p>
        <div className="an-grid">
          <Figure title={t('What we hold, from when')} definition={text.coverageTimeline}
            table={<DataTable caption={t('What we hold, from when')} rows={text.timeline} columns={[
              { key: 'd', label: t('From'), value: (r) => r[0] }, { key: 'w', label: t('What'), value: (r) => r[1] }]} />}
            source={<>{t('Retention')}: {text.retention(meta.data?.retention.raw_positions_days ?? 30, meta.data?.retention.cleaned_positions_days ?? 90)}</>} />
          <Figure title={t('Positions by source')} definition={text.coverageSources}
            table={<DataTable caption={t('Positions by source')} rows={coverage.data?.by_source ?? []} columns={[
              { key: 's', label: t('Source'), value: (r) => r.source },
              { key: 'd', label: t('Days'), value: (r) => f(r.days), numeric: true },
              { key: 'p', label: t('Cleaned positions'), value: (r) => f(r.positions), numeric: true }]} />}
            source={<SourceLine names={['AIS (cleaned track)']} />} />
          <Figure title={t('Leg coverage')} definition={text.coverageLegs}
            table={<DataTable caption={t('Leg coverage')} rows={[
              { label: t('Legs on cleared feeds'), value: num(s ?? {}, 'coverage_cleared') },
              { label: t('Other legs'), value: num(s ?? {}, 'coverage_other') }]} columns={[
              { key: 'l', label: t('Legs'), value: (r) => r.label },
              { key: 'v', label: t('Median share of hours with a position'), value: (r) => formatShare(r.value, lang), numeric: true }]} />}
            source={<SourceLine names={['AIS']} />} />
        </div>
        <p>{text.coverageMap} <a href="/analysis/heatmap">{t('Heat map and lane map')}</a></p>
        {summary.data && (
          <p className="an-note">{t('Cells hidden under the five-ship rule in this build')}: {Object.entries(summary.data.suppressed_cells)
            .map(([table, cells]) => `${text.tables[table] ?? table} ${f(cells)}`).join(' · ')}</p>
        )}
      </section>

      {/* METHODS */}
      <section id="methods">
        <h3>Route repair · method 3</h3>
        <p>For completed legs, we check AIS gaps of three hours or 50 km and land crossings, ignoring moves under 2 km. We prefer a repeated historical passage, then a clear direct passage or the shortest available sea-lane path. Estimates replace the gap distance in TTW calculations. Missing tracks, coarse coastlines, vessel restrictions and weather limit accuracy. GLEC adjustments stay downstream.</p>
        <p>Routing by <a href="https://github.com/genthalili/searoute-py">Gent Halili, searoute-py</a> using ORNL and Eurostat lanes. Land checks by roaring-landmask using GSHHG (Wessel and Smith).</p>
        <h2>{t('Methods and sources')}</h2>
        {text.methods.map(([title, body]) => (
          <details key={title}><summary>{title}</summary><p>{body}</p></details>
        ))}
        {methods.data && (
          <details>
            <summary>{t('Auxiliary engine and boiler power by class (Fourth IMO GHG Study, Table 17)')}</summary>
            <DataTable caption={t('Auxiliary engine and boiler power by class (Fourth IMO GHG Study, Table 17)')}
              rows={methods.data.classes.flatMap((c) => c.size_bins.map((b) => ({ ...b, c })))} columns={[
                { key: 'c', label: t('Class'), value: (r) => classLabel(r.c.class, lang) },
                { key: 'b', label: t('Table 17 size bin'), value: (r) => `${r.c.table17_type}, ${r.table17_bin}` },
                { key: 'l', label: t('AIS length below'), value: (r) => (r.below_length_m === null ? '–' : `${r.below_length_m} m`), numeric: true },
                { key: 'a', label: t('Auxiliary kW (berth / anchor / manoeuvring / sea)'), value: (r) => Object.values(r.auxiliary_kw).join(' / '), numeric: true },
                { key: 'o', label: t('Boiler kW (berth / anchor / manoeuvring / sea)'), value: (r) => Object.values(r.boiler_kw).join(' / '), numeric: true },
                { key: 'm', label: t('Modelled in port'), value: (r) => (r.c.modelled_in_port ? t('yes') : t('no')) },
              ]} />
            <p>{t('Fuel per kWh')}: {t('auxiliary engines')} {methods.data.sfc_g_kwh.auxiliary.VLSFO} g (VLSFO) / {methods.data.sfc_g_kwh.auxiliary.MGO} g (MGO), {t('boilers')} {methods.data.sfc_g_kwh.boiler.VLSFO} g / {methods.data.sfc_g_kwh.boiler.MGO} g. {t('CO₂ per tonne of fuel')}: VLSFO {methods.data.co2_per_tonne_fuel.VLSFO}, MGO {methods.data.co2_per_tonne_fuel.MGO}.</p>
            <ul>{methods.data.references.map((reference) => <li key={reference}>{reference}</li>)}</ul>
          </details>
        )}
        <h3>{t('Sources and credits')}</h3>
        <ul>
          {(summary.data?.sources ?? []).map((source) => (
            <li key={source.key}><b>{source.name}</b> ({source.licence}{source.cleared_for_commercial_use ? '' : ', ' + t('not cleared for commercial use')}): {source.credit}</li>
          ))}
        </ul>
        <p className="an-note">
          {t('Method version')} {summary.data?.method_version ?? '–'} · {t('built')} {summary.data?.built_at ? new Date(summary.data.built_at).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' : '–'}
          {' · '}{t('a cell needs at least five different ships')} · {PRODUCT_NAME}
        </p>
      </section>
    </PageShell>
  )
}

function formatMonth(id: string, lang: Lang): string {
  const [year, month] = id.split('-').map(Number)
  return new Intl.DateTimeFormat(lang === 'de' ? 'de-DE' : 'en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(Date.UTC(year, month - 1, 1)))
}

const BAND_ORDER = ['<50 m', '50-100 m', '100-200 m', '200-300 m', '>=300 m', 'other', 'unknown']
const sortBands = (rows: { key: string; ships: number }[]) =>
  [...rows].sort((a, b) => BAND_ORDER.indexOf(a.key) - BAND_ORDER.indexOf(b.key))

function phaseRows(s: Row | null | undefined, t: (text: string) => string) {
  if (!s) return []
  const value = (key: string) => num(s, key) ?? 0
  return [
    { label: t('Under way'), mid: value('sea_t'), low: value('sea_t_low'), high: value('sea_t_high') },
    { label: t('At anchor'), mid: value('leg_anchored_t') + value('port_anchored_t'),
      low: value('leg_anchored_t_low') + value('port_anchored_t_low'), high: value('leg_anchored_t_high') + value('port_anchored_t_high') },
    { label: t('At berth'), mid: value('berth_t') + value('leg_berthed_t'),
      low: value('berth_t_low') + value('leg_berthed_t_low'), high: value('berth_t_high') + value('leg_berthed_t_high') },
    { label: t('Other time in port'), mid: value('port_other_t'), low: value('port_other_t_low'), high: value('port_other_t_high') },
  ]
}

/** CO₂ by class as four small panels (one per phase): position, not colour, tells phases apart. */
function classPhases(rows: Row[], lang: Lang, t: (text: string) => string) {
  const phases: [string, string][] = [['sea_t', t('Under way')], ['anchored_t', t('At anchor')], ['berth_t', t('At berth')], ['port_other_t', t('Other')]]
  const data = rows.flatMap((row) => phases.map(([key, phase]) => ({
    label: classLabel(String(row.vessel_class), lang), phase,
    mid: num(row, key) ?? 0, low: num(row, `${key}_low`) ?? 0, high: num(row, `${key}_high`) ?? 0,
  })))
  const labels = rows.map((row) => classLabel(String(row.vessel_class), lang))
  return () => ({
    marginLeft: labelMargin(labels),
    height: 60 + labels.length * 24,
    fx: { label: null, domain: phases.map(([, phase]) => phase), ...axis },
    x: { grid: true, label: 'kt CO₂', transform: (value: number) => value / 1000, ticks: 3, ...axis },
    y: { label: null, domain: labels, ...axis },
    marks: [
      Plot.frame({ stroke: GRID }),
      Plot.barX(data, { fx: 'phase', y: 'label', x: 'mid', fill: BAR, insetTop: 3, insetBottom: 3, tip: { fill: SURFACE } }),
      Plot.ruleY(data, { fx: 'phase', y: 'label', x1: 'low', x2: 'high', stroke: INK, strokeWidth: 1 }),
    ],
  }) as Plot.PlotOptions
}

/** Port × class shares as a cividis heat table with the share printed in every cell. */
function mixTable(ports: Pick<Ports['ports'][number], 'name' | 'calls' | 'classes'>[], lang: Lang) {
  const data = ports.flatMap((port) => port.classes.map((c) => ({
    port: port.name, cls: classLabel(c.vessel_class, lang), share: c.calls / port.calls,
  })))
  const classes = [...new Set(data.map((d) => d.cls))]
  const thresholds = [1, 2, 3, 4, 5, 6].map((i) => i / 7)
  const step = (share: number) => thresholds.filter((x) => share >= x).length
  return () => ({
    marginLeft: labelMargin(ports.map((port) => port.name)),
    marginBottom: 110,
    height: 130 + ports.length * 26,
    x: { label: null, domain: classes, tickRotate: -35, ...axis },
    y: { label: null, domain: ports.map((port) => port.name), ...axis },
    color: { type: 'threshold', domain: thresholds, range: [...CIVIDIS] },
    marks: [
      Plot.cell(data, { x: 'cls', y: 'port', fill: 'share', inset: 1, tip: { fill: SURFACE } }),
      Plot.text(data, { x: 'cls', y: 'port', text: (d: { share: number }) => formatShare(d.share, lang),
        fill: (d: { share: number }) => inkOn(step(d.share)), fontSize: 10 }),
    ],
  }) as Plot.PlotOptions
}

/** Share of under-way hours by speed, one small panel per class (no colour coding). */
function speedProfile(profiles: Fleet['speed_profile'], lang: Lang, unit: string) {
  const data = profiles.flatMap((profile) => {
    const total = profile.bins.reduce((sum, bin) => sum + bin.hours, 0) || 1
    return profile.bins.map((bin) => ({ cls: classLabel(profile.vessel_class, lang), knots: bin.knots + 0.5, share: bin.hours / total }))
  })
  const classes = [...new Set(data.map((d) => d.cls))]
  return () => ({
    marginLeft: labelMargin(classes) ,
    height: 40 + classes.length * 46,
    fy: { label: null, domain: classes, ...axis },
    x: { label: 'kn', domain: [0, 26], ...axis },
    y: { label: unit, axis: null },
    marks: [
      Plot.areaY(data, { fy: 'cls', x: 'knots', y: 'share', fill: BAR, fillOpacity: 0.35, curve: 'step' }),
      Plot.lineY(data, { fy: 'cls', x: 'knots', y: 'share', stroke: BAR, strokeWidth: 2, curve: 'step', tip: { fill: SURFACE } }),
      Plot.ruleY([0], { stroke: MUTED }),
    ],
  }) as Plot.PlotOptions
}

function dailyChart(days: Row[], key: 'calls' | 'legs' | 'ships', lang: Lang) {
  const data = days.map((d) => ({ day: new Date(String(d.day) + 'T00:00:00Z'), value: num(d, key) ?? 0 }))
  return () => ({
    height: 180,
    marginLeft: 52,
    x: { type: 'utc', label: null, ...axis },
    y: { grid: true, label: null, zero: true, ...axis },
    marks: [
      Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
      Plot.lineY(data, { x: 'day', y: 'value', stroke: BAR, strokeWidth: 2 }),
      Plot.dot(data, { x: 'day', y: 'value', fill: BAR, r: 3 }),
      Plot.tip(data, Plot.pointerX({ x: 'day', y: 'value', fill: SURFACE,
        title: (d: { day: Date; value: number }) => `${formatDay(d.day.toISOString(), lang)}: ${formatNumber(d.value, lang)}` })),
    ],
  }) as Plot.PlotOptions
}


function TrafficDays({ kind, choices, params, lang }: {
  kind: 'lanes' | 'ports'
  choices: { id: string; name: string }[]
  params: Record<string, string | undefined>
  lang: Lang
}) {
  const t = useT()
  const [choice, setChoice] = useState('')
  const selected = choices.find((row) => row.id === choice) ?? choices[0]
  const detail = useAnalysis<Record<string, { days: Row[] }[]>>(
    selected ? analysisUrl(kind + '/' + selected.id, params) : null,
  )
  if (!selected) return null
  const days = detail.data?.[kind][0]?.days ?? []
  const metric = kind === 'ports' ? 'calls' : 'legs'
  const title = kind === 'ports' ? t('Port calls per day') : t('Lane departures per day')
  return <>
    <div className="an-filters">
      <label>{kind === 'ports' ? t('Port') : t('Lane')}
        <select value={selected.id} onChange={(event) => setChoice(event.target.value)}>
          {choices.map((row) => <option value={row.id} key={row.id}>{row.name}</option>)}
        </select>
      </label>
    </div>
    {detail.error ? <p className="warn">{t('The analysis could not be loaded.')}</p> :
      <Figure title={title} definition={kind === 'ports' ? copy[lang].daily : t('Completed legs within the period by departure day (UTC). Days with fewer than five ships are omitted.')}
        empty={!days.length}
        chart={<PlotChart label={title} make={dailyChart(days, metric, lang)} />}
        table={<DataTable caption={title} rows={days} columns={[
          { key: 'd', label: t('Day (UTC)'), value: (r) => formatDay(String(r.day), lang) },
          { key: 'c', label: t('Count'), value: (r) => formatNumber(num(r, metric), lang), numeric: true },
          { key: 's', label: t('Ships'), value: (r) => formatNumber(num(r, 'ships'), lang), numeric: true },
        ]} />}
        source={<SourceLine names={kind === 'ports' ? ['AIS', 'Hong Kong Marine Department'] : ['AIS']} />} />}
  </>
}
