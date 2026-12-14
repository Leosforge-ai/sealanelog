export interface PortCallInput {
  call_id: string
  port_id: string
  port_name?: string | null
  port_country?: string | null
  arrival_ts: string
  departure_ts: string | null
}

export interface PortCallRow {
  id: string
  port: string
  country: string
  arrival: string
  departure: string | null
  duration: string
}

/** "35 min", "3 h 20 min", "2 d 4 h". */
export function durationText(milliseconds: number): string {
  const minutes = Math.max(0, Math.round(milliseconds / 60_000))
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`
  const days = Math.floor(hours / 24)
  return hours % 24 ? `${days} d ${hours % 24} h` : `${days} d`
}

/** Newest arrival first. A call with no departure is still in port and runs until `now`. */
export function portCallRows(calls: PortCallInput[], now: number): PortCallRow[] {
  return calls
    .map((call) => ({ call, arrival: Date.parse(call.arrival_ts) }))
    .filter(({ arrival }) => Number.isFinite(arrival))
    .sort((a, b) => b.arrival - a.arrival)
    .map(({ call, arrival }) => {
      const departure = call.departure_ts ? Date.parse(call.departure_ts) : NaN
      const end = Number.isFinite(departure) ? departure : now
      return {
        id: call.call_id,
        port: call.port_name || call.port_id,
        country: call.port_country ?? '',
        arrival: call.arrival_ts,
        departure: Number.isFinite(departure) ? call.departure_ts : null,
        duration: durationText(end - arrival),
      }
    })
}
