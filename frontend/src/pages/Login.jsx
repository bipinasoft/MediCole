import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Field } from '../components/ui'

function DesktopSetup({ onDone }) {
  const [tab, setTab] = useState('link')
  const [f, setF] = useState({ central_url: '', shop_code: '', sync_key: '', device_name: 'Counter 1',
    shop_name: '', admin_username: '', admin_password: '', admin_full_name: '' })
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setMsg('')
    try {
      const r = await api.post('/api/sync/setup', { ...f, standalone: tab === 'standalone' })
      setMsg(r.message); onDone()
    } catch (err) { setMsg(err.message) }
    setBusy(false)
  }
  return (
    <form className="login-card" onSubmit={submit}>
      <h2>Set up this computer</h2>
      <div className="tabs">
        <button type="button" className={tab === 'link' ? 'on' : ''} onClick={() => setTab('link')}>Connect to my shop (recommended)</button>
        <button type="button" className={tab === 'standalone' ? 'on' : ''} onClick={() => setTab('standalone')}>Use without internet</button>
      </div>
      {tab === 'link' ? <>
        <p className="muted">Ask your Super Admin for the server address, shop code and sync key. Internet is needed only for this first setup — after that billing works offline too.</p>
        <Field label="Server address" required><input value={f.central_url} onChange={set('central_url')} placeholder="https://billing.yourcompany.in" /></Field>
        <Field label="Shop code" required><input value={f.shop_code} onChange={set('shop_code')} placeholder="e.g. RNMED" /></Field>
        <Field label="Sync key" required><input value={f.sync_key} onChange={set('sync_key')} /></Field>
        <Field label="Computer name"><input value={f.device_name} onChange={set('device_name')} /></Field>
      </> : <>
        <p className="muted">All data stays only on this computer. Take regular backups of the data file.</p>
        <Field label="Shop name" required><input value={f.shop_name} onChange={set('shop_name')} /></Field>
        <Field label="Owner name"><input value={f.admin_full_name} onChange={set('admin_full_name')} /></Field>
        <Field label="Login username" required><input value={f.admin_username} onChange={set('admin_username')} /></Field>
        <Field label="Password" required><input type="password" value={f.admin_password} onChange={set('admin_password')} /></Field>
      </>}
      {msg && <div className="alert">{msg}</div>}
      <button className="btn primary big" disabled={busy}>{busy ? 'Please wait…' : 'Save & Continue'}</button>
    </form>
  )
}

export default function Login() {
  const { login } = useAuth()
  const [info, setInfo] = useState(null)
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const loadInfo = () => api.get('/api/sync/info').then(setInfo).catch(() => setInfo({}))
  useEffect(() => { loadInfo() }, [])

  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr('')
    try { await login(u.trim(), p) } catch (e2) { setErr(e2.message) }
    setBusy(false)
  }

  return (
    <div className="login-page">
      <div className="login-hero">
        <img className="login-logo" src="./brand/medicole-logo-reversed.svg" alt="MediCole" />
        <p className="tagline">Billing, stock and expiry, sorted.</p>
        <p className="hindi">स्कैन करें, बिल बनाएं, एक्सपायरी से बचें।</p>
        <p className="by">by Coledra Solutions</p>
        {info?.shop_name && <p className="shop-chip">{info.shop_name}</p>}
      </div>
      {info?.needs_setup ? <DesktopSetup onDone={loadInfo} /> : (
        <form className="login-card" onSubmit={submit}>
          <h2>Log in</h2>
          <Field label="Username"><input autoFocus value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" /></Field>
          <Field label="Password"><input type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" /></Field>
          {err && <div className="alert">{err}</div>}
          <button className="btn primary big" disabled={busy}>{busy ? 'Checking…' : 'Log in'}</button>
          {info?.mode === 'desktop' && <p className="muted center">Works without internet. Data syncs when online.</p>}
        </form>
      )}
    </div>
  )
}
