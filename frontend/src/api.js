// Small API client. The web app and the desktop app both talk to "/api" on the same origin
// (desktop: the local offline server; web: the central server).
const API_BASE = import.meta.env.VITE_API_BASE || ''

export function getToken() { return localStorage.getItem('rn_token') }
export function setToken(t) { t ? localStorage.setItem('rn_token', t) : localStorage.removeItem('rn_token') }
export function getShopId() { return localStorage.getItem('rn_shop_id') }
export function setShopId(id) { id ? localStorage.setItem('rn_shop_id', id) : localStorage.removeItem('rn_shop_id') }

async function request(method, path, body, opts = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const shopId = getShopId()
  if (shopId) headers['X-Shop-Id'] = shopId
  let payload
  if (body instanceof FormData) payload = body
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }

  let res
  try {
    res = await fetch(API_BASE + path, { method, headers, body: payload })
  } catch (e) {
    throw new Error('Cannot connect to the server. Check that the application/server is running.')
  }
  if (res.status === 401 && !path.startsWith('/api/auth/login')) {
    setToken(null)
    window.dispatchEvent(new Event('rn-logout'))
  }
  if (opts.raw) return res
  const text = await res.text()
  const data = text ? JSON.parse(text) : null
  if (!res.ok) {
    let msg = data?.detail || `Error ${res.status}`
    if (Array.isArray(msg)) msg = msg.map(d => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join(', ')
    throw new Error(msg)
  }
  return data
}

async function download(path, filename) {
  const res = await request('GET', path, undefined, { raw: true })
  if (!res.ok) {
    let msg = `Error ${res.status}`
    try { msg = (await res.json()).detail || msg } catch { /* ignore */ }
    throw new Error(msg)
  }
  const blob = await res.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 3000)
}

async function openBlob(path) {
  const res = await request('GET', path, undefined, { raw: true })
  if (!res.ok) throw new Error('File not found')
  window.open(URL.createObjectURL(await res.blob()), '_blank')
}

export const api = {
  get: (p) => request('GET', p),
  post: (p, b) => request('POST', p, b ?? {}),
  put: (p, b) => request('PUT', p, b ?? {}),
  del: (p) => request('DELETE', p),
  raw: (p) => request('GET', p, undefined, { raw: true }),
  download,
  openBlob,
}

export function qs(params) {
  const s = new URLSearchParams()
  Object.entries(params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') s.append(k, v) })
  const str = s.toString()
  return str ? `?${str}` : ''
}
