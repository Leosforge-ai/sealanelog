import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { de } from './de'

/** English and German. English texts are the keys; a missing German entry falls back to English. */
export type Lang = 'en' | 'de'
export const LANG_KEY = 'sln_lang'
export const languages: { id: Lang; label: string; name: string }[] = [
  { id: 'en', label: 'EN', name: 'English' },
  { id: 'de', label: 'DE', name: 'Deutsch' },
]

export const isLang = (value: unknown): value is Lang => value === 'en' || value === 'de'

/** Saved choice first, then the browser language; English when neither says German. */
export function detectLang(): Lang {
  try {
    const stored = window.localStorage.getItem(LANG_KEY)
    if (isLang(stored)) return stored
  } catch { /* storage blocked: fall through */ }
  const preferred = typeof navigator === 'undefined' ? [] : navigator.languages ?? [navigator.language]
  return preferred.some((tag) => tag?.toLowerCase().startsWith('de')) ? 'de' : 'en'
}

let current: Lang = 'en'
export const currentLang = () => current

/** Translate `text` (the English wording) for `lang`; `{name}` placeholders are filled from `params`. */
export function translate(lang: Lang, text: string, params?: Record<string, string | number>): string {
  const template = lang === 'de' ? de[text] ?? text : text
  return params ? template.replace(/\{(\w+)\}/g, (match: string, name: string) => String(params[name] ?? match)) : template
}

const LangContext = createContext<{ lang: Lang; setLang: (lang: Lang) => void }>({ lang: 'en', setLang: () => {} })

export function LangProvider({ children, lang: fixed }: { children: ReactNode; lang?: Lang }) {
  const [lang, setLangState] = useState<Lang>(() => fixed ?? detectLang())
  current = lang
  useEffect(() => { document.documentElement.lang = lang }, [lang])
  const setLang = useCallback((next: Lang) => {
    setLangState(next)
    try { window.localStorage.setItem(LANG_KEY, next) } catch { /* the choice just is not remembered */ }
  }, [])
  const value = useMemo(() => ({ lang, setLang }), [lang, setLang])
  return <LangContext.Provider value={value}>{children}</LangContext.Provider>
}

export const useLang = () => useContext(LangContext)

/** `t('English text')` for the active language. Components that call it re-render on a language change. */
export function useT() {
  const { lang } = useContext(LangContext)
  return useCallback((text: string, params?: Record<string, string | number>) => translate(lang, text, params), [lang])
}

/** Language switch: two links that stay readable and reachable by keyboard on every page. */
export function LanguageSwitch({ className = '' }: { className?: string }) {
  const { lang, setLang } = useLang()
  return (
    <span className={className} role="group" aria-label={translate(lang, 'Language')}>
      {languages.map(({ id, label, name }, index) => (
        <span key={id}>
          {index > 0 && <span aria-hidden="true"> / </span>}
          <button type="button" lang={id} aria-pressed={lang === id} aria-label={name} title={name}
            className={`rounded px-1 underline-offset-2 hover:underline focus-visible:underline tap:min-h-[44px] tap:min-w-[44px] ${
              lang === id ? 'font-bold text-white' : ''}`}
            onClick={() => setLang(id)}>{label}</button>
        </span>
      ))}
    </span>
  )
}
