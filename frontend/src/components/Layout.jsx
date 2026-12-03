import { useEffect, useState } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { useToast } from './ui'
import { fmtDateTime } from '../utils'

const MENU = [
  { to: '/dashboard', icon: '🏠', label: 'Home', perm: 'stock_view', needShop: true },
  { to: '/billing', icon: '🧾', label: 'New Bill', perm: 'billing', key: 'F2', needShop: true },
  { to: '/bills', icon: '📄', label: 'Bills / Returns', perm: 'billing', needShop: true },
  { to: '/orders', icon: '🛍', label: 'Online Orders', perm: 'online_orders', feature: 'online_orders', needShop: true },
  { to: '/stock-in', icon: '📦', label: 'Purchase / Stock In', perm: 'stock_in', key: 'F3', needShop: true },
  { to: '/stock', icon: '📊', label: 'Balance Stock', perm: 'stock_view', key: 'F4', needShop: true },
  { to: '/expiry', icon: '⏰', label: 'Expiry & Returns', perm: 'stock_view', key: 'F6', needShop: true },
  { to: '/purchase-orders', icon: '🛒', label: 'Purchase Orders', perm: 'purchase_order', feature: 'purchase_orders', needShop: true },
  { to: '/medicines', icon: '💊', label: 'Medicines', perm: 'stock_view', needShop: true },
  { to: '/labels', icon: '🏷', label: 'Labels', perm: 'stock_view', needShop: true },
  { to: '/parties', icon: '👥', label: 'Customers / Suppliers', perm: 'billing', needShop: true },
  { to: '/reports', icon: '📈', label: 'Reports', perm: 'reports', needShop: true },
  { to: '/gst', icon: '🧮', label: 'GST Returns', perm: 'gst', needShop: true },
  { to: '/accounts', icon: '💰', label: 'Expenses / Accounts', perm: 'accounts', feature: 'accounts', needShop: true },
  { to: '/users', icon: '🔑', label: 'Staff', perm: 'users' },
  { to: '/shops', icon: '🏪', label: 'All Shops', perm: 'shops' },
  { to: '/settings', icon: '⚙️', label: 'Settings', needShop: true },
]

function SyncBadge() {
  const { mode } = useAuth()
  const toast = useToast()
  const [st, setSt] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = () => api.get('/api/sync/status').then(setSt).catch(() => {})
  useEffect(() => {
    if (mode !== 'desktop') return
    load()
    const t = setInterval(load, 30000)
    return () => clearInterval(t)
  }, [mode])
  if (mode !== 'desktop' || !st) return null
  if (!st.linked) return <span className="sync off" title="Standalone – data stays on this computer">💾 Standalone</span>
  const run = async () => {
    setBusy(true)
    try {
      const r = await api.post('/api/sync/run')
      r.ok ? toast.ok(r.message) : toast.warn(r.message)
    } catch (e) { toast.error(e.message) }
    setBusy(false); load()
  }
  const cls = !st.online ? 'off' : st.pending_total ? 'pending' : 'ok'
  const label = !st.online ? 'Offline' : st.pending_total ? `${st.pending_total} to sync` : 'Synced'
  return (
    <button className={`sync ${cls}`} onClick={run} disabled={busy}
      title={`Last sync: ${st.last_sync_at ? fmtDateTime(st.last_sync_at) : 'never'}${st.last_sync_error ? '\n' + st.last_sync_error : ''}\nClick to sync now`}>
      {busy ? '⏳ Syncing…' : `${st.online ? '🟢' : '🔴'} ${label}`}
    </button>
  )
}

export default function Layout({ children }) {
  const { user, shop, profile, logout, can, has, isSuper, selectShop } = useAuth()
  const [menuOpen, setMenuOpen] = useState(false)
  const nav = useNavigate()
  const loc = useLocation()
  const [collapsed, setCollapsed] = useState(localStorage.getItem('rn_menu_small') === '1')
  const posFull = loc.pathname === '/billing' && localStorage.getItem('rn_pos_mode') === '1'

  // Keyboard shortcuts for quick counter work
  useEffect(() => {
    const onKey = (e) => {
      const map = { F2: '/billing', F3: '/stock-in', F4: '/stock', F6: '/expiry' }
      if (map[e.key] && (shop || !isSuper)) { e.preventDefault(); nav(map[e.key]) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [nav, shop, isSuper])

  const items = MENU.filter(m => (!m.perm || can(m.perm)) && (!m.needShop || shop) && (!m.feature || has(m.feature)))
  useEffect(() => { setMenuOpen(false) }, [loc.pathname])

  return (
    <div className={`app ${collapsed ? 'small' : ''} ${posFull ? 'pos-full' : ''} ${menuOpen ? 'menu-open' : ''}`}>
      {menuOpen && <div className="side-back" onClick={() => setMenuOpen(false)} />}
      <aside className="side">
        <div className="brand" onClick={() => { const v = !collapsed; setCollapsed(v); localStorage.setItem('rn_menu_small', v ? '1' : '0') }}>
          <img className="brand-mark" src="./brand/medicole-mark.svg" alt="MediCole" />{!collapsed && <span className="brand-name">Medi<i>Cole</i></span>}
        </div>
        <nav>
          {items.map(m => (
            <NavLink key={m.to} to={m.to} className={({ isActive }) => isActive ? 'active' : ''} title={m.label}>
              <span className="ico">{m.icon}</span>
              {!collapsed && <span className="lbl">{m.label}</span>}
              {!collapsed && m.key && <kbd>{m.key}</kbd>}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="main">
        <header className="top">
          <div className="shopname">
            <button className="btn ghost hamburger" onClick={() => setMenuOpen(!menuOpen)} aria-label="Menu">☰</button>
            {profile?.shops?.length > 1 && (
              <select className="shop-switch" value={shop?.id || ''} onChange={(e) => selectShop(e.target.value)} title="Switch store">
                {profile.shops.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            )}
            {shop ? <><b className={profile?.shops?.length > 1 ? 'hide-mobile' : ''}>{shop.name}</b><small>{[shop.city, shop.drug_license_20 && `DL: ${shop.drug_license_20}`].filter(Boolean).join(' · ')}</small></>
              : <b>Super Admin – select a shop</b>}
            {isSuper && shop && <button className="btn small ghost" onClick={async () => { await selectShop(null); nav('/shops') }}>Change shop</button>}
          </div>
          <div className="topright">
            <SyncBadge />
            <span className="who">👤 {user?.full_name} <small>({profile?.role_label}{profile?.plan && shop ? ` · ${profile.plan}` : ''})</small></span>
            <button className="btn small" onClick={logout}>Logout</button>
          </div>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  )
}
