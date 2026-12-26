// The contact page follows docs/CONTACT_FORM_STANDARD.md: same fields in the same order, same limits, honeypot, Turnstile box, note, button.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const source = readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', 'src', 'pages', 'Contact.tsx'), 'utf8')
const form = source.slice(source.indexOf('<form'), source.indexOf('</form>'))

test('fields come in the standard order', () => {
  const names = [...form.matchAll(/ name="(\w+)"/g)].map(m => m[1])
  assert.deepEqual(names, ['name', 'email', 'message', 'website'])
  assert.ok(form.indexOf('ref={box}') > form.indexOf('name="website"'), 'Turnstile box after the honeypot')
  assert.ok(form.indexOf('form-note') > form.indexOf('ref={box}') && form.indexOf('form-note') < form.indexOf('type="submit"'), 'note between the widget and the button')
})

test('limits, required fields and a plain post match the standard', () => {
  assert.match(form, /method="post" action="\/api\/contact"/)
  assert.match(form, /id="name" name="name" type="text" maxLength=\{100\} autoComplete="name"/)
  assert.match(form, /id="email" name="email" type="email" maxLength=\{254\} autoComplete="email" required/)
  assert.match(form, /id="message" name="message" rows=\{8\} minLength=\{10\} maxLength=\{2000\} required/)
  assert.match(form, /name="website" type="text" tabIndex=\{-1\} autoComplete="off"/)
  assert.match(form, /className="trap[^"]*" aria-hidden="true"/)
  assert.doesNotMatch(source, /fetch\('\/api\/contact'|preventDefault/, 'no script-driven submit: the answer is a 303 to a page')
})

test('labels, note, privacy link and the widget settings use the standard', () => {
  for (const text of ["t('Name')} <span className=\"muted\">{t('(optional)')", "t('Email address')} <span className=\"muted\">{t('(for the reply)')", "t('Message')} <span className=\"muted\">{t('(10 to 2000 characters)')",
    "Email address and message are needed so I can answer. I use them only for that, and the site does not store them", 'href="/datenschutz#contact-form"', "t('Send')"]) {
    assert.ok(form.includes(text), text)
  }
  assert.match(source, /render\(element, \{ sitekey: SITE_KEY, theme, language \}\)/)
  assert.match(source, /render=explicit/)
})

test('the privacy notice names the reply address among the delivery metadata', () => {
  const notice = readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', 'src', 'pages', 'Datenschutz.tsx'), 'utf8')
  assert.match(notice, /die von Ihnen angegebene Antwortadresse, den Betreff/)
  assert.match(notice, /the reply address you give, the subject/)
})
