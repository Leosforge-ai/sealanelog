import type { Port } from '../types/maritime'
import { useT } from '../i18n'

/** Discloses port values filled in from AIS berth stays (see docs/DATA_SOURCES.md). */
export default function PortInferences({ port }: { port: Port }) {
  const t = useT()
  const inferred = port.inferred ?? []
  if (!inferred.length) return null
  const moved = inferred.find((zone) => zone.kind === 'reference')
  const terminals = inferred.filter((zone) => zone.kind === 'terminal')
  const days = (first: string, last: string) => first === last ? first : `${first} – ${last}`
  return (
    <div className="mx-4 mb-3 text-xs muted">
      <p className="font-semibold">{t('Inferred from AIS, not registry data')}</p>
      {moved && (
        <p>{t('Position moved to where ships berth: {stays} stays of {ships} ships, {days}. The registry puts it at {lat}, {lon}.', {
          stays: moved.stays, ships: moved.ships, days: days(moved.first_day, moved.last_day),
          lat: moved.registry_latitude?.toFixed(4) ?? '?', lon: moved.registry_longitude?.toFixed(4) ?? '?',
        })}</p>
      )}
      {terminals.length > 0 && (
        <p>{t('{count} terminal areas added where ships berth outside the registry geofence: {stays} stays of {ships} ships, {days}.', {
          count: terminals.length,
          stays: terminals.reduce((sum, zone) => sum + zone.stays, 0),
          ships: terminals.reduce((sum, zone) => sum + zone.ships, 0),
          days: days(terminals.map((zone) => zone.first_day).sort()[0],
            terminals.map((zone) => zone.last_day).sort().at(-1) ?? ''),
        })}</p>
      )}
    </div>
  )
}
