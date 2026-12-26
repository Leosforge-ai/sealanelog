// The contact function with a faked Turnstile and a faked email provider. Run: node --test tests/
import test from 'node:test'
import assert from 'node:assert/strict'
import worker from '../public/_worker.js'

const env = {
  SEALANELOG_EMAIL_API_KEY: 'fake-token-123',
  SEALANELOG_TURNSTILE_SECRET_KEY: 'fake-secret-456',
  EMAIL_ACCOUNT_ID: '0123456789abcdef0123456789abcdef',
  ASSETS: { fetch: async () => new Response('asset') },
}
const SECRET_MESSAGE = 'Hello, this is a private message about something.'

function post(fields, { origin = 'https://sealanelog.leosforge.xyz', type = 'application/x-www-form-urlencoded', raw } = {}) {
  return new Request('https://sealanelog.leosforge.xyz/api/contact', {
    method: 'POST',
    headers: { origin, 'content-type': type },
    body: raw ?? new URLSearchParams({ email: 'ada@example.org', message: SECRET_MESSAGE, 'cf-turnstile-response': 'tok', ...fields }).toString(),
  })
}

// Fakes the two outbound services and records the calls; spies on every console method.
function harness({ verdict = { success: true, hostname: 'sealanelog.leosforge.xyz' }, sendStatus = 200, sendBody = {} } = {}) {
  const calls = []
  const logged = []
  const realFetch = globalThis.fetch
  const realConsole = {}
  for (const m of ['log', 'info', 'warn', 'error', 'debug']) {
    realConsole[m] = console[m]
    console[m] = (...args) => logged.push(args.map(String).join(' '))
  }
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init })
    if (String(url).includes('siteverify')) return Response.json(verdict)
    return Response.json(sendBody, { status: sendStatus })
  }
  return {
    calls, logged,
    restore() { globalThis.fetch = realFetch; Object.assign(console, realConsole) },
  }
}

async function run(request, options) {
  const h = harness(options)
  try {
    const response = await worker.fetch(request, env)
    return { response, calls: h.calls, logged: h.logged }
  } finally { h.restore() }
}

const location = r => new URL(r.headers.get('location')).pathname + new URL(r.headers.get('location')).search

test('a valid message is sent once, from noreply to contact, with its own token', async () => {
  const { response, calls } = await run(post({ name: 'Ada' }))
  assert.equal(response.status, 303)
  assert.equal(location(response), '/contact/sent')
  assert.equal(calls.length, 2)
  const send = calls[1]
  assert.equal(send.url, 'https://api.cloudflare.com/client/v4/accounts/0123456789abcdef0123456789abcdef/email/sending/send')
  assert.equal(send.init.headers.authorization, 'Bearer fake-token-123')
  const mail = JSON.parse(send.init.body)
  assert.equal(mail.from, 'noreply@contact-form.leosforge.xyz')
  assert.equal(mail.subject, 'SeaLaneLog Kontaktformular', 'fixed subject: no message words reach the provider metadata')
  assert.equal(mail.to, 'contact@leosforge.xyz')
  assert.equal(mail.reply_to, 'ada@example.org')
  assert.match(mail.text, /^SeaLaneLog Kontaktformular\n=+\n\nName: +Ada\nE-Mail: +ada@example.org\n/)
  assert.match(mail.text, /private message/)
  assert.doesNotMatch(calls[0].init.body.toString(), /private message/, 'the message never goes to Turnstile')
  assert.match(calls[0].init.body.toString(), /secret=fake-secret-456/)
  assert.doesNotMatch(calls[0].init.body.toString(), /remoteip/)
})

test('honeypot: looks like success, sends nothing', async () => {
  const { response, calls } = await run(post({ website: 'http://spam.example' }))
  assert.equal(location(response), '/contact/sent')
  assert.equal(calls.length, 0)
})

test('oversize bodies are refused before any service is called', async () => {
  const big = await run(post({ message: 'x'.repeat(2001) }))
  assert.equal(location(big.response), '/contact/error?code=400')
  const huge = await run(post({}, { raw: 'message=' + 'a'.repeat(30000) }))
  assert.equal(location(huge.response), '/contact/error?code=413')
  const declared = new Request('https://sealanelog.leosforge.xyz/api/contact', {
    method: 'POST',
    headers: { origin: 'https://sealanelog.leosforge.xyz', 'content-type': 'application/x-www-form-urlencoded', 'content-length': '999999' },
    body: 'message=x',
  })
  const d = await run(declared)
  assert.equal(location(d.response), '/contact/error?code=413')
  assert.equal(huge.calls.length + big.calls.length + d.calls.length, 0)
})

test('spam and malformed requests are rejected', async () => {
  const cases = [
    ['too short', post({ message: 'too short' }), 400],
    ['no token', post({ 'cf-turnstile-response': '' }), 403],
    ['token too long', post({ 'cf-turnstile-response': 't'.repeat(2049) }), 403],
    ['name with a line break', post({ name: 'Ada\nE-Mail: boss@example.org' }), 400],
    ['name with a control character', post({ name: 'Ad\u0001a' }), 400],
    ['email with a control character', post({ email: 'a\u0001b@example.org' }), 400],
    ['no email address', post({ email: '' }), 400],
    ['bad email address', post({ email: 'not-an-address' }), 400],
    ['old field name reply_to', post({ reply_to: 'ada@example.org' }), 400],
    ['name too long', post({ name: 'x'.repeat(101) }), 400],
    ['email too long', post({ email: 'a'.repeat(250) + '@example.org' }), 400],
    ['control characters', post({ message: 'hello there\u0000 friend, longer text' }), 400],
    ['unknown field', post({ extra: '1' }), 400],
    ['other origin', post({}, { origin: 'https://evil.example' }), 403],
    ['json body', post({}, { type: 'application/json', raw: '{}' }), 415],
  ]
  for (const [label, request, code] of cases) {
    const { response, calls } = await run(request)
    assert.equal(location(response), `/contact/error?code=${code}`, label)
    assert.equal(calls.length, 0, label)
  }
  const get = await run(new Request('https://sealanelog.leosforge.xyz/api/contact'))
  assert.equal(get.response.status, 405)
})

test('failed Turnstile or wrong hostname sends nothing', async () => {
  for (const verdict of [{ success: false }, { success: true, hostname: 'evil.example' }, { success: true }, { success: 'true', hostname: 'sealanelog.leosforge.xyz' }]) {
    const { response, calls } = await run(post({}), { verdict })
    assert.equal(location(response), '/contact/error?code=403')
    assert.equal(calls.length, 1)
  }
})

test('provider failures give a code, never a 5xx', async () => {
  const known = await run(post({}), { sendStatus: 403, sendBody: { errors: [{ code: 10000 }] } })
  assert.equal(known.response.status, 303)
  assert.equal(location(known.response), '/contact/error?code=10000')
  const unknown = await run(post({}), { sendStatus: 500, sendBody: { detail: SECRET_MESSAGE } })
  assert.equal(location(unknown.response), '/contact/error?code=424')
})

test('not configured: refuses with 412', async () => {
  const h = harness()
  try {
    const response = await worker.fetch(post({}), { ...env, SEALANELOG_EMAIL_API_KEY: undefined })
    assert.equal(location(response), '/contact/error?code=412')
    assert.equal(h.calls.length, 0)
  } finally { h.restore() }
})

test('the token is read from SEALANELOG_EMAIL_API_KEY (the name in the Pages project), else from the older EMAIL_API_TOKEN', async () => {
  for (const names of [{ SEALANELOG_EMAIL_API_KEY: 'key-name' }, { SEALANELOG_EMAIL_API_KEY: undefined, EMAIL_API_TOKEN: 'token-name' }]) {
    const h = harness()
    try {
      const response = await worker.fetch(post({}), { ...env, ...names })
      assert.equal(location(response), '/contact/sent', JSON.stringify(Object.keys(names)))
      const send = h.calls.find((c) => /email\/sending\/send/.test(c.url))
      assert.ok(send, 'the email is sent')
      const expected = names.SEALANELOG_EMAIL_API_KEY ?? names.EMAIL_API_TOKEN
      assert.equal(new Headers(send.init.headers).get('authorization'), `Bearer ${expected}`)
    } finally { h.restore() }
  }
})

test('nothing is logged, and no reply carries message, address or token', async () => {
  const runs = [
    await run(post({ name: 'Ada' })),
    await run(post({}), { sendStatus: 500, sendBody: { detail: SECRET_MESSAGE } }),
    await run(post({}), { verdict: { success: false } }),
    await run(post({ message: 'short' })),
  ]
  for (const { response, logged } of runs) {
    assert.deepEqual(logged, [])
    const seen = [...response.headers].join('\n') + (await response.text())
    assert.doesNotMatch(seen, /private message|ada@example|fake-token|fake-secret/)
  }
})

test('other paths go to the static assets', async () => {
  const response = await worker.fetch(new Request('https://sealanelog.leosforge.xyz/impressum'), env)
  assert.equal(await response.text(), 'asset')
})

test('the older secret name TURNSTILE_SECRET_KEY is read if SEALANELOG_TURNSTILE_SECRET_KEY is missing', async () => {
  const h = harness()
  try {
    const response = await worker.fetch(post({}), { ...env, SEALANELOG_TURNSTILE_SECRET_KEY: undefined, TURNSTILE_SECRET_KEY: 'old-secret' })
    assert.equal(location(response), '/contact/sent')
    assert.match(h.calls[0].init.body.toString(), /secret=old-secret/)
  } finally { h.restore() }
})

test('a client that drops the connection mid-upload gets the error page, never a 5xx', async () => {
  const body = new ReadableStream({ start(controller) { controller.enqueue(new TextEncoder().encode('message=abc')); controller.error(new Error('aborted')) } })
  const request = new Request('https://sealanelog.leosforge.xyz/api/contact', {
    method: 'POST', headers: { origin: 'https://sealanelog.leosforge.xyz', 'content-type': 'application/x-www-form-urlencoded' }, body, duplex: 'half',
  })
  const { response, calls } = await run(request)
  assert.equal(response.status, 303)
  assert.equal(location(response), '/contact/error?code=413')
  assert.equal(calls.length, 0)
})

test('an empty key secret falls back to the older name instead of failing', async () => {
  const h = harness()
  try {
    await worker.fetch(post({}), { ...env, SEALANELOG_EMAIL_API_KEY: '', EMAIL_API_TOKEN: 'older-token' })
    const send = h.calls.find((c) => /email\/sending\/send/.test(c.url))
    assert.ok(send)
    assert.equal(new Headers(send.init.headers).get('authorization'), 'Bearer older-token')
  } finally { h.restore() }
})

test('the mail is multipart: a plain text part and a simple HTML part with the same content', async () => {
  const { calls } = await run(post({ name: 'Ada', message: 'Zeile eins\nZeile zwei\n\nAbsatz drei' }))
  const mail = JSON.parse(calls[1].init.body)
  assert.equal(mail.subject, 'SeaLaneLog Kontaktformular')
  assert.equal(mail.from, 'noreply@contact-form.leosforge.xyz')
  assert.match(mail.text, /^SeaLaneLog Kontaktformular\n=+\n\nName: +Ada\nE-Mail: +ada@example\.org\n/)
  assert.doesNotMatch(mail.text, /Sprache/)
  assert.doesNotMatch(mail.html, />Sprache</)
  assert.match(mail.text, /Zeit: +\d{2}\.\d{2}\.\d{4}, \d{2}:\d{2} \(Europe\/Berlin\)\n/)
  assert.match(mail.text, /\nNachricht\n-+\nZeile eins\nZeile zwei\n\nAbsatz drei\n\n--\nGesendet über das Kontaktformular auf sealanelog.leosforge.xyz\./)
  assert.match(mail.text, /Antworten geht an den Absender \(Reply-To\)/)
  assert.match(mail.html, /^<!doctype html>/)
  assert.ok(mail.html.includes('border-top:5px solid #4f8ef3'), 'the Cut mark colour is the accent')
  assert.ok(mail.html.includes('href="mailto:ada@example.org"'), 'the address is a mailto link')
  assert.ok(mail.html.includes('Zeile eins<br>Zeile zwei<br><br>Absatz drei'), 'line breaks of the message are kept')
  assert.match(mail.html, /Europe\/Berlin/)
  assert.ok(mail.html.includes('prefers-color-scheme:dark') && mail.html.includes('name="color-scheme" content="light dark"'), 'light and dark')
  assert.doesNotMatch(mail.html, /<img|<script|<link|src=|url\(|https?:\/\/|@import/, 'no images, scripts or remote resources')
})

test('every visitor input is HTML-escaped in the HTML part and left as typed in the text part', async () => {
  const hostile = { name: '<img src=x onerror=alert(1)>', email: 'r&d@example.org', message: 'a <script>alert("x")</script> & "q" \'s\'' }
  const { response, calls } = await run(post(hostile))
  assert.equal(response.status, 303)
  const mail = JSON.parse(calls[1].init.body)
  assert.ok(mail.html.includes('&lt;img src=x onerror=alert(1)&gt;'))
  assert.ok(mail.html.includes('href="mailto:r&amp;d@example.org"') && mail.html.includes('>r&amp;d@example.org</a>'))
  assert.ok(mail.html.includes('a &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &quot;q&quot; &#39;s&#39;'))
  assert.doesNotMatch(mail.html, /<img|<script|onerror=alert\(1\)>|<b>/)
  assert.match(mail.text, /Name: +<img src=x onerror=alert\(1\)>\n/)
  assert.ok(mail.text.includes('a <script>alert("x")</script> & "q" \'s\''))
  assert.equal(mail.reply_to, 'r&d@example.org')
})

test('long words cannot widen the mail, and a crafted address is not turned into a link', async () => {
  const { calls } = await run(post({ name: 'n'.repeat(100), message: 'https://example.org/' + 'x'.repeat(200) + '\n\tTab  zwei' }))
  const mail = JSON.parse(calls[1].init.body)
  assert.ok(mail.html.includes('table-layout:fixed') && mail.html.includes('overflow-wrap:anywhere') && mail.html.includes('white-space:pre-wrap'))
  const crafted = await run(post({ email: 'x?cc=other@evil.example' }))
  const sent = JSON.parse(crafted.calls[1].init.body)
  assert.doesNotMatch(sent.html, /mailto:/)
  assert.ok(sent.html.includes('x?cc=other@evil.example'), 'shown as text')
  assert.equal(sent.reply_to, 'x?cc=other@evil.example')
})
