import type { ReactNode } from 'react'
import { useTheme } from '../hooks/useTheme'
import { themeChoiceLabels, themeChoiceOrder, type ThemeChoice } from '../utils/colourMode'
import { useT } from '../i18n'

const icon = 'size-5'
const icons: Record<ThemeChoice, ReactNode> = {
  system: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><circle cx="12" cy="12" r="8.5" /><path d="M12 3.5v17a8.5 8.5 0 0 0 0-17Z" fill="currentColor" /></svg>,
  light: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8" /></svg>,
  dark: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z" /></svg>,
}

/** Three-way choice for the map's layer settings: follow the system, light, or dark. The chosen one shows a tick and its name. */
export function ThemeSegment() {
  const t = useT()
  const { choice, setChoice } = useTheme()
  return (
    <div role="group" aria-label={t('Theme')} className="flex items-center justify-between gap-3 text-xs font-medium text-ink tap:text-sm">
      {t('Theme')}
      <div className="flex rounded-xl border border-line-strong p-0.5">
        {themeChoiceOrder.map((id) => (
          <button type="button" key={id} aria-pressed={choice === id} data-theme-choice={id}
            className={`chip rounded-lg px-2.5 py-1 text-xs font-medium transition-colors tap:min-h-[44px] tap:px-3 tap:text-sm ${
              choice === id ? 'bg-mark/25 text-ink' : 'text-ink hover:bg-sunken'}`}
            onClick={() => setChoice(id)}>{t(themeChoiceLabels[id])}</button>
        ))}
      </div>
    </div>
  )
}

/** One button for the page header: shows the current choice's icon, and a click goes to the next one (system, light, dark). */
export function ThemeCycle() {
  const t = useT()
  const { choice, setChoice } = useTheme()
  const next = themeChoiceOrder[(themeChoiceOrder.indexOf(choice) + 1) % themeChoiceOrder.length]
  return (
    <button type="button" data-theme-cycle
      className="grid size-11 place-items-center rounded-full border border-line-strong text-ink hover:bg-sunken"
      aria-label={t('Theme: {name}. Switch to {next}.', { name: t(themeChoiceLabels[choice]), next: t(themeChoiceLabels[next]) })}
      title={t('Theme: {name}. Switch to {next}.', { name: t(themeChoiceLabels[choice]), next: t(themeChoiceLabels[next]) })}
      onClick={() => setChoice(next)}>
      {icons[choice]}
    </button>
  )
}
