/* Consent for Cloudflare Web Analytics. Loaded with defer from <head> (vite.config.ts adds the tag when VITE_CF_BEACON_TOKEN is set):
     <script src="/consent.js" defer data-token="<32 hex, the public Web Analytics token>"></script>
   Without a token nothing happens: no banner, no beacon, the "Statistics settings" buttons stay hidden (they show only under html.consent-on).
   The beacon (static.cloudflareinsights.com) is added to the page only after "Accept", never by the HTML itself.
   The choice is one localStorage entry (no cookie), versioned so that changed wording asks again.
   Do Not Track and Global Privacy Control count as "decline": no banner, no beacon. */
(function () {
  var tag = document.currentScript
  var token = tag ? (tag.getAttribute('data-token') || '') : ''
  if (!/^[0-9a-f]{32}$/.test(token)) return

  var KEY = 'sln_consent'
  var VERSION = 1 // raise when the banner text or the processing changes
  var BEACON = 'https://static.cloudflareinsights.com/beacon.min.js'
  var TEXT = {
    de: {
      title: 'Anonyme Besuchsstatistik?',
      body: 'Wenn Sie zustimmen, misst Cloudflare (als Auftragsverarbeiter) mit Cloudflare Web Analytics, wie diese Seite genutzt wird: ' +
        'anonyme Seitenaufrufe, Referrer, Geräte- und Browsertyp, Land und Ladeleistung der Seite. Es werden keine Cookies gesetzt. ' +
        'Ohne Ihre Zustimmung wird nichts davon geladen oder gesendet. Ihre Wahl wird nur in Ihrem Browser gespeichert und gilt, bis Sie sie ändern.',
      privacy: 'Datenschutzerklärung',
      privacyHref: '/datenschutz',
      accept: 'Akzeptieren',
      decline: 'Ablehnen',
      close: 'Schließen',
      closeHint: 'Schließen ohne Auswahl gilt als Ablehnung: Es wird nichts gespeichert, und der Hinweis erscheint beim nächsten Seitenaufruf wieder.',
      state: 'Aktuelle Einstellung: ',
      on: 'Statistik erlaubt.',
      off: 'Statistik nicht erlaubt.',
      none: 'noch nicht gewählt.',
      later: 'Eine Änderung wirkt ab dem nächsten Seitenaufruf.',
      signal: 'Ihr Browser sendet „Do Not Track“ oder „Global Privacy Control“. Das gilt als Ablehnung: Die Statistik bleibt aus.'
    },
    en: {
      title: 'Anonymous visit statistics?',
      body: 'If you agree, Cloudflare (as processor) uses Cloudflare Web Analytics to measure how this site is used: ' +
        'anonymous page visits, referrer, device and browser type, country and page load performance. No cookies are set. ' +
        'Without your consent none of this is loaded or sent. Your choice is stored only in your browser and stays until you change it.',
      privacy: 'Privacy notice',
      privacyHref: '/datenschutz',
      accept: 'Accept',
      decline: 'Decline',
      close: 'Close',
      closeHint: 'Closing without a choice counts as declining: nothing is stored, and the notice appears again on the next page load.',
      state: 'Current setting: ',
      on: 'statistics allowed.',
      off: 'statistics not allowed.',
      none: 'not chosen yet.',
      later: 'A change takes effect from the next page load.',
      signal: 'Your browser sends Do Not Track or Global Privacy Control. That counts as declining: statistics stay off.'
    }
  }
  var root = document.documentElement
  // The app sets <html lang> from its language switch (English or German) and navigates without reloading: the notice follows that attribute.
  function pageLang() { return (root.lang || 'en').slice(0, 2) === 'de' ? 'de' : 'en' }
  var lang = pageLang()
  var t = TEXT[lang]
  var panel = null
  var opener = null
  var beaconLoaded = false

  function signal() {
    var n = navigator
    return n.doNotTrack === '1' || window.doNotTrack === '1' || n.msDoNotTrack === '1' || n.globalPrivacyControl === true
  }
  function stored() {
    try {
      var o = JSON.parse(localStorage.getItem(KEY))
      if (o && o.v === VERSION && typeof o.analytics === 'boolean') return o.analytics
    } catch (e) { /* no entry, unreadable or storage blocked: not chosen */ }
    return null
  }
  function save(analytics) {
    try { localStorage.setItem(KEY, JSON.stringify({ v: VERSION, analytics: analytics })) } catch (e) { /* the choice then applies to this page only */ }
  }
  function loadBeacon() {
    if (beaconLoaded) return
    beaconLoaded = true
    var s = document.createElement('script')
    s.defer = true
    s.src = BEACON
    s.setAttribute('data-cf-beacon', JSON.stringify({ token: token }))
    document.head.appendChild(s)
  }
  function el(name, cls, text) {
    var e = document.createElement(name)
    if (cls) e.className = cls
    if (text) e.textContent = text
    return e
  }
  function button(cls, text, action) {
    var b = el('button', cls, text)
    b.type = 'button'
    b.setAttribute('data-consent', action)
    return b
  }
  function reserveSpace() {
    if (!panel) return
    root.style.setProperty('--consent-h', panel.offsetHeight + 'px')
  }
  function close(returnFocus) {
    if (!panel) return
    panel.parentNode.removeChild(panel)
    panel = null
    root.classList.remove('consent-open')
    root.style.removeProperty('--consent-h')
    if (returnFocus && opener) opener.focus()
    opener = null
  }
  function open(fromLink, keepFocus) {
    var back = opener
    var hadFocus = panel && panel.contains(document.activeElement)
    close(false)
    opener = fromLink || back || null
    lang = pageLang()
    t = TEXT[lang]
    var s = stored()
    var ignored = signal()
    panel = el('section', 'consent')
    panel.id = 'consent'
    panel.setAttribute('role', 'region')
    panel.setAttribute('aria-labelledby', 'consent-title')
    panel.tabIndex = -1
    var inner = el('div', 'consent-in')
    var h = el('h2', 'consent-title', t.title)
    h.id = 'consent-title'
    inner.appendChild(h)
    var p = el('p', 'consent-text', t.body + ' ')
    var a = el('a', '', t.privacy)
    a.href = t.privacyHref
    p.appendChild(a)
    inner.appendChild(p)
    if (opener) {
      inner.appendChild(el('p', 'consent-state', ignored ? t.signal : t.state + (s === null ? t.none : s ? t.on : t.off) + ' ' + t.later))
    }
    var actions = el('div', 'consent-actions')
    if (!ignored) {
      actions.appendChild(button('consent-btn', t.accept, 'accept'))
      actions.appendChild(button('consent-btn', t.decline, 'decline'))
    }
    var c = button('consent-close', t.close, 'close')
    c.title = t.closeHint
    actions.appendChild(c)
    inner.appendChild(actions)
    panel.appendChild(inner)
    panel.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('button[data-consent]') : null
      if (!b) return
      var what = b.getAttribute('data-consent')
      if (what === 'accept') { save(true); loadBeacon() } else if (what === 'decline') { save(false) }
      close(true)
    })
    panel.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(true) })
    document.body.insertBefore(panel, document.body.firstChild)
    root.classList.add('consent-open')
    reserveSpace()
    if ((fromLink && !keepFocus) || hadFocus) panel.focus()
  }

  function start() {
    root.classList.add('consent-on') // shows the [data-consent-open] buttons, also those React draws later
    new MutationObserver(function () { if (panel && pageLang() !== lang) open(null, true) }).observe(root, { attributes: true, attributeFilter: ['lang'] })
    document.addEventListener('click', function (e) {
      var l = e.target.closest ? e.target.closest('[data-consent-open]') : null
      if (l) { e.preventDefault(); open(l) }
    })
    window.addEventListener('resize', reserveSpace)
    if (signal()) return // counts as decline: nothing loads, no banner
    var s = stored()
    if (s === true) loadBeacon()
    else if (s === null) open(null)
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start)
  else start()
})()
