// Sets the theme before the first paint, so a saved or system light theme never flashes dark. A separate file, not an inline script,
// so a strict script-src keeps working. Keep in step with resolveTheme in src/utils/colourMode.ts.
(function () {
  var root = document.documentElement
  var choice = 'system'
  try { choice = window.localStorage.getItem('sln_theme') || 'system' } catch (error) { /* storage blocked */ }
  var systemDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches
  var dark = choice === 'dark' || (choice !== 'light' && systemDark)
  root.classList.add(dark ? 'theme-dark' : 'theme-light')
  root.dataset.theme = dark ? 'dark' : 'light'
})()
