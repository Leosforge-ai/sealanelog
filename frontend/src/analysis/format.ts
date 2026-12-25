/** Number formatting, class names and heat-map bins for the analysis pages (pure, node-tested). */

export type Lang = 'en' | 'de'

const locale = (lang: Lang) => (lang === 'de' ? 'de-DE' : 'en-GB')

/** A count or measure with sensible precision: 12,345 · 123 · 12.3 · 1.23 · 0.12. */
export function formatNumber(value: number | null | undefined, lang: Lang = 'en'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '–'
  const magnitude = Math.abs(value)
  const digits = magnitude >= 100 ? 0 : magnitude >= 10 ? 1 : magnitude >= 1 ? 2 : 2
  return new Intl.NumberFormat(locale(lang), { maximumFractionDigits: digits }).format(value)
}

/** Tonnes as t, kt or Mt. */
export function formatTonnes(value: number | null | undefined, lang: Lang = 'en'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '–'
  const magnitude = Math.abs(value)
  if (magnitude >= 1e6) return `${formatNumber(value / 1e6, lang)} Mt`
  if (magnitude >= 1e3) return `${formatNumber(value / 1e3, lang)} kt`
  return `${formatNumber(value, lang)} t`
}

/** A central value with its low-high band: "440 kt (290–600 kt)". */
export function formatRange(
  central: number | null | undefined, low: number | null | undefined, high: number | null | undefined,
  lang: Lang = 'en', format: (value: number | null | undefined, lang: Lang) => string = formatTonnes,
): string {
  const main = format(central, lang)
  if (low === null || low === undefined || high === null || high === undefined) return main
  return `${main} (${format(low, lang)}–${format(high, lang)})`
}

export function formatShare(value: number | null | undefined, lang: Lang = 'en'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '–'
  return new Intl.NumberFormat(locale(lang), { style: 'percent', maximumFractionDigits: 0 }).format(value)
}

export function formatHours(value: number | null | undefined, lang: Lang = 'en'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '–'
  return `${formatNumber(value, lang)} h`
}

/** Short day label of an ISO date or timestamp, in UTC. */
export function formatDay(iso: string | null | undefined, lang: Lang = 'en'): string {
  if (!iso) return '–'
  const date = new Date(iso.length === 10 ? iso + 'T00:00:00Z' : iso)
  if (!Number.isFinite(date.getTime())) return '–'
  return new Intl.DateTimeFormat(locale(lang), { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(date)
}

export const CLASS_LABELS: Record<string, { en: string; de: string }> = {
  container_lt_2000_teu: { en: 'Container <2,000 TEU', de: 'Container <2.000 TEU' },
  container_2000_8000_teu: { en: 'Container 2,000–8,000 TEU', de: 'Container 2.000–8.000 TEU' },
  container_gt_8000_teu: { en: 'Container >8,000 TEU', de: 'Container >8.000 TEU' },
  bulk_carrier: { en: 'Bulk carrier', de: 'Massengutfrachter' },
  oil_tanker: { en: 'Oil tanker', de: 'Öltanker' },
  chemical_tanker: { en: 'Chemical tanker', de: 'Chemikalientanker' },
  lng_carrier: { en: 'LNG carrier', de: 'LNG-Tanker' },
  roro: { en: 'Ro-ro', de: 'Ro-Ro' },
  general_cargo: { en: 'General cargo', de: 'Stückgutfrachter' },
  passenger_ferry: { en: 'Passenger / ferry', de: 'Passagierschiff / Fähre' },
  other: { en: 'Other', de: 'Andere' },
  Fishing: { en: 'Fishing', de: 'Fischerei' },
  Tug: { en: 'Tug', de: 'Schlepper' },
  HighSpeed: { en: 'High speed', de: 'Hochgeschwindigkeit' },
  Pleasure: { en: 'Pleasure', de: 'Freizeit' },
}

export function classLabel(key: string, lang: Lang = 'en'): string {
  return CLASS_LABELS[key]?.[lang] ?? key
}

/** Flag name from an ISO 3166 alpha-2 code, or the code itself. */
export function flagLabel(code: string, lang: Lang = 'en'): string {
  if (!/^[A-Z]{2}$/.test(code)) return code === 'other' ? (lang === 'de' ? 'Andere' : 'Other') : code
  try {
    return new Intl.DisplayNames([locale(lang)], { type: 'region' }).of(code) ?? code
  } catch {
    return code
  }
}

/**
 * Class breaks for a heat map: `bins - 1` thresholds at quantiles of the positive values on a log
 * scale, so a few busy cells do not wash out the rest. Thresholds are rounded to two significant
 * digits for a readable legend and kept strictly increasing.
 */
export function heatThresholds(values: number[], bins = 7): number[] {
  const sorted = values.filter((value) => Number.isFinite(value) && value > 0).sort((a, b) => a - b)
  if (sorted.length === 0) return []
  const round = (value: number) => {
    const power = 10 ** (Math.floor(Math.log10(value)) - 1)
    return Math.round(value / power) * power
  }
  const out: number[] = []
  for (let i = 1; i < bins; i += 1) {
    const value = round(sorted[Math.min(sorted.length - 1, Math.floor((i / bins) * sorted.length))])
    if (out.length === 0 || value > out[out.length - 1]) out.push(value)
  }
  return out
}

/** Index of the bin a value falls in (0 = below the first threshold). */
export function binOf(value: number, thresholds: number[]): number {
  let index = 0
  while (index < thresholds.length && value >= thresholds[index]) index += 1
  return index
}

/** Legend labels of the bins: "< 1.2", "1.2–3.4", …, "≥ 56". */
export function binLabels(thresholds: number[], lang: Lang = 'en'): string[] {
  if (thresholds.length === 0) return []
  const f = (value: number) => formatNumber(value, lang)
  return [
    `< ${f(thresholds[0])}`,
    ...thresholds.slice(1).map((value, i) => `${f(thresholds[i])}–${f(value)}`),
    `≥ ${f(thresholds[thresholds.length - 1])}`,
  ]
}

/** South-west corner and size of a grid cell as [longitude, latitude] polygon (GeoJSON order). */
export function cellPolygon(latIndex: number, lonIndex: number, cellDeg: number): [number, number][] {
  const lat = latIndex * cellDeg
  const lon = lonIndex * cellDeg
  return [[lon, lat], [lon + cellDeg, lat], [lon + cellDeg, lat + cellDeg], [lon, lat + cellDeg], [lon, lat]]
}
