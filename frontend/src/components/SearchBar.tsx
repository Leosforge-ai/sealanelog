import { useEffect, useRef, useState } from 'react'
import { API_BASE_URL } from '../config'
import { useT } from '../i18n'
import { validCoordinates, type LiveVessel, type Port, type VesselSummary } from '../types/maritime'

type Hit = LiveVessel | Port
const label = (hit: Hit) => 'mmsi' in hit ? hit.name || String(hit.mmsi) : hit.name
const description = (hit: Hit) => 'mmsi' in hit
  ? [`MMSI ${hit.mmsi}`, hit.imo && `IMO ${hit.imo}`].filter(Boolean).join(' · ')
  : hit.unlocode || hit.country_code

function match(value: string, query: string) {
  const lower = value.toLowerCase()
  if (lower.includes(query)) return 0
  if (/^\d+$/.test(query)) return Infinity
  let next = 0
  for (const character of lower) {
    if (character === query[next] && ++next === query.length) return 1
  }
  return Infinity
}

interface Props {
  vessels: LiveVessel[]
  ports: Port[]
  onSelect: (hit: Hit) => void
}

export default function SearchBar({ vessels, ports, onSelect }: Props) {
  const t = useT()
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [remote, setRemote] = useState<{ query: string; results: Hit[]; incomplete: boolean }>()
  const term = query.trim().toLowerCase()
  const form = useRef<HTMLFormElement>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!term || !open) return
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)])
    const path = (`?search=${encodeURIComponent(term)}&limit=12`)
    const timer = window.setTimeout(async () => {
      async function search<T>(resource: string): Promise<T[]> {
        const response = await fetch(API_BASE_URL + resource + path, { signal })
        if (!response.ok) throw new Error(String(response.status))
        const data = await response.json()
        if (!Array.isArray(data)) throw new Error('Expected search results')
        return data
      }
      const [ships, portResults] = await Promise.allSettled([
        search<VesselSummary>('/api/vessels'), search<Port>('/api/ports'),
      ])
      if (controller.signal.aborted) return
      setRemote({
        query: term,
        results: [
          ...(ships.status === 'fulfilled' ? ships.value : []).map(({ lat, lon, ...ship }) =>
            ({ ...ship, latitude: lat, longitude: lon })),
          ...(portResults.status === 'fulfilled' ? portResults.value : []),
        ].filter(validCoordinates),
        incomplete: ships.status === 'rejected' || portResults.status === 'rejected',
      })
    }, 220)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [term, open])

  const results: Hit[] = []
  if (open && term) {
    const known = new Set<number | string>()
    const candidates = [...vessels, ...ports, ...(remote?.query === term ? remote.results : [])]
      .map((hit) => ({ hit, score: match(`${label(hit)} ${description(hit)}`, term) }))
      .filter(({ score }) => Number.isFinite(score))
      .sort((a, b) => a.score - b.score)
    for (const { hit } of candidates) {
      const id = 'mmsi' in hit ? hit.mmsi : hit.port_id
      if (known.has(id)) continue
      known.add(id)
      results.push(hit)
      if (results.length === 8) break
    }
  }

  function select(hit: Hit) {
    setOpen(false)
    setQuery(label(hit))
    onSelect(hit)
  }

  return (
    <form ref={form} className="min-w-0 flex-1 md:relative" role="search"
      onBlur={(event) => { if (!form.current?.contains(event.relatedTarget as Node | null)) setOpen(false) }}
      onSubmit={(event) => {
      event.preventDefault()
      if (results.length) select(results[0])
    }}>
      <label htmlFor="maritime-search" className="sr-only">{t('Find a vessel or port')}</label>
      <input ref={input} id="maritime-search" type="search" autoComplete="off" enterKeyHint="search"
        placeholder={t('Search vessel, MMSI, IMO, port')} value={query} onFocus={() => setOpen(true)}
        className="glass-input w-full rounded-lg border border-white/20 px-2.5 py-1.5 text-xs text-slate-50 placeholder:text-slate-400 tap:min-h-[44px] tap:text-base"
        onChange={(event) => { setQuery(event.target.value); setOpen(true) }}
        onKeyDown={(event) => {
          if (event.key === 'Escape') setOpen(false)
          if (event.key === 'ArrowDown') {
            event.preventDefault()
            form.current?.querySelector<HTMLButtonElement>('[data-result]')?.focus()
          }
        }} />
      {open && term && (
        <div className="glass absolute left-0 right-0 top-full z-30 mt-2 max-h-[50dvh] overflow-y-auto rounded-xl p-1 text-sm md:max-h-72 md:text-xs"
          onKeyDown={(event) => {
            const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[data-result]')]
            const at = buttons.indexOf(document.activeElement as HTMLButtonElement)
            if (event.key === 'ArrowDown') { event.preventDefault(); buttons[Math.min(buttons.length - 1, at + 1)]?.focus() }
            if (event.key === 'ArrowUp') { event.preventDefault(); if (at <= 0) input.current?.focus(); else buttons[at - 1].focus() }
            if (event.key === 'Escape') { setOpen(false); input.current?.focus() }
          }}>
          {results.length > 0 && (
            <ul>
              {results.map((hit) => (
                <li key={'mmsi' in hit ? hit.mmsi : hit.port_id}>
                  <button type="button" data-result className="w-full rounded-md px-2 py-1.5 text-left hover:bg-white/10 tap:min-h-[44px]"
                    onClick={() => select(hit)}>
                    <strong className="block font-medium text-slate-100">{label(hit)}</strong>
                    <small className="text-slate-300">{description(hit)}</small>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {remote?.query !== term && !results.length && <p role="status" className="p-2 text-slate-300">{t('Searching…')}</p>}
          {remote?.query === term && !results.length && (
            <p role="status" className="p-2 text-slate-300">{remote.incomplete ? t('No matches in available data.') : t('No matches.')}</p>
          )}
        </div>
      )}
    </form>
  )
}
