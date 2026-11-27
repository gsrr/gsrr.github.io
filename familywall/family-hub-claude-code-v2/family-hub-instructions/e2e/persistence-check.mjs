// Verifies the data created by the E2E flow is still there (run after restart/recreate).
// Usage: node persistence-check.mjs <baseUrl> <label>
const [, , base = 'http://localhost:8081', label = 'check'] = process.argv
const jar = new Map()

async function call(method, path, body) {
  const headers = { 'Content-Type': 'application/json', Cookie: [...jar].map(([k, v]) => `${k}=${v}`).join('; ') }
  if (jar.has('fh_csrf')) headers['X-CSRF-Token'] = jar.get('fh_csrf')
  const r = await fetch(`${base}/api${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined })
  for (const c of r.headers.getSetCookie()) {
    const [kv] = c.split(';')
    const i = kv.indexOf('=')
    jar.set(kv.slice(0, i), kv.slice(i + 1))
  }
  if (!r.ok) throw new Error(`${method} ${path} -> ${r.status} ${await r.text()}`)
  return r.status === 204 ? null : r.json()
}

await call('GET', '/auth/csrf')
await call('POST', '/auth/login', { username: 'alice_e2e', password: 'e2e-password-123' })
const families = await call('GET', '/families')
const fam = families.find((f) => f.name === 'E2E 陳家')
const notes = await call('GET', `/families/${fam.id}/notes`)
const accounts = await call('GET', `/families/${fam.id}/bank/accounts`)
const txs = await call('GET', `/families/${fam.id}/bank/accounts/${accounts[0].id}/transactions`)
const notifications = await call('GET', '/notifications?limit=100')
const openRequests = await call('GET', `/families/${fam.id}/bank/requests?status=open`)

const result = {
  families: families.length,
  notes: notes.map((n) => `${n.title}|${n.category}|${n.shared}|${n.period_type}`),
  balance: accounts[0].balance,
  transactions: txs.total,
  notifications: notifications.items.length,
  unread: notifications.unread,
  open_requests: openRequests.map((r) => `${r.kind}|${r.amount}|${r.status}`),
}
const expected = {
  families: 2,
  notes: ['繳學費|education|true|weekly'],
  balance: '749.50',
  transactions: 4,
  // Alice (banker): 4 notifications from the smoke flow + 1 created while she was disconnected
  notifications: 5,
  unread: 1,
  open_requests: ['deposit|5.00|pending_banker_confirmation'],
}
const ok = JSON.stringify(result) === JSON.stringify(expected)
console.log(`[${label}] ${ok ? 'PASS' : 'FAIL'} ${JSON.stringify(result)}`)
process.exit(ok ? 0 : 1)
