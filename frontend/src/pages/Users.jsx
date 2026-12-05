import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Badge, Field, Modal, useToast } from '../components/ui'
import { fmtDateTime } from '../utils'

const GROUPS = [
  ['Billing', ['billing', 'rx_sale', 'give_discount', 'approve_discount', 'change_bill_date', 'sale_return', 'sale_cancel']],
  ['Stock', ['stock_view', 'stock_in', 'stock_adjust', 'purchase_order', 'medicines', 'suppliers']],
  ['Customers', ['customers', 'online_orders']],
  ['Money & reports', ['view_profit', 'reports', 'gst', 'accounts']],
  ['Admin', ['users', 'settings']],
]

export default function Users() {
  const { isSuper, shop, user: me } = useAuth()
  const toast = useToast()
  const [users, setUsers] = useState([])
  const [roles, setRoles] = useState([])
  const [allPerms, setAllPerms] = useState({})
  const [shops, setShops] = useState([])
  const [edit, setEdit] = useState(null)
  const load = () => api.get('/api/users').then(setUsers)
  useEffect(() => {
    load(); api.get('/api/users/roles').then(r => { setRoles(r.roles); setAllPerms(r.all_permissions) })
    if (isSuper) api.get('/api/shops').then(setShops)
  }, []) // eslint-disable-line

  const roleDefaults = (role) => roles.find(r => r.role === role)?.permissions || []
  const save = async () => {
    try {
      const body = { ...edit }
      if (!body.password) delete body.password
      if (!body.approval_pin) delete body.approval_pin
      const isSelf = edit.id && edit.id === me?.id
      if (!isSelf) {
        if (edit._custom) body.custom_permissions = edit._perms
        else body.use_role_defaults = true
        body.max_discount_pct = edit.max_discount_pct === '' || edit.max_discount_pct === null || edit.max_discount_pct === undefined ? null : +edit.max_discount_pct
      } else {
        delete body.max_discount_pct; delete body.extra_shop_ids; delete body.role; delete body.is_active
      }
      ;['_custom', '_perms', 'effective_permissions', 'role_label', 'shop_name', 'has_custom_permissions', 'has_pin'].forEach(k => delete body[k])
      edit.id ? await api.put(`/api/users/${edit.id}`, body) : await api.post('/api/users', body)
      toast.ok('Staff saved'); setEdit(null); load()
    } catch (e) { toast.error(e.message) }
  }
  const assignable = roles.filter(r => r.can_assign)
  const open = (u) => {
    let extra = []
    try { extra = JSON.parse(u.extra_shop_ids || '[]') } catch { /* */ }
    setEdit({ ...u, password: '', approval_pin: '', _custom: u.has_custom_permissions, _perms: u.effective_permissions, extra_shop_ids: extra })
  }
  const togglePerm = (p) => setEdit(e => ({ ...e, _custom: true, _perms: e._perms.includes(p) ? e._perms.filter(x => x !== p) : [...e._perms, p] }))

  return (
    <div className="card">
      <div className="head-row">
        <h2>🔑 Staff & permissions {shop && <small className="muted">– {shop.name}</small>}</h2>
        <button className="btn primary" onClick={() => { const r = assignable.find(x => x.role === 'CASHIER')?.role || assignable[0]?.role; setEdit({ role: r, shop_id: shop?.id, is_active: true, _custom: false, _perms: roleDefaults(r), extra_shop_ids: [] }) }}>+ Add staff</button>
      </div>
      <table className="tbl">
        <thead><tr><th>Name</th><th>Username</th><th>Role</th>{isSuper && <th>Shop</th>}<th>Discount limit</th><th>Last login</th><th>Status</th><th></th></tr></thead>
        <tbody>{users.map(u => (
          <tr key={u.id}><td>{u.full_name}<div className="muted small">{u.phone}</div></td><td>{u.username}</td>
            <td>{u.role_label}{u.has_custom_permissions && <Badge color="blue">custom</Badge>}</td>
            {isSuper && <td>{u.shop_name || '—'}</td>}
            <td>{u.effective_permissions.includes('give_discount') || u.role === 'SUPER_ADMIN' ? (u.max_discount_pct ?? `${shop?.default_max_discount ?? 10} (shop)`) + '%' : 'No discount'}</td>
            <td>{fmtDateTime(u.last_login)}</td><td>{u.is_active ? <Badge color="green">Active</Badge> : <Badge color="red">Disabled</Badge>}</td>
            <td><button className="btn small ghost" onClick={() => open(u)}>Edit</button></td></tr>
        ))}</tbody>
      </table>

      {edit && (
        <Modal wide title={edit.id ? `Edit ${edit.full_name}` : 'New staff'} onClose={() => setEdit(null)} footer={<button className="btn primary" onClick={save}>Save</button>}>
          <div className="grid3">
            <Field label="Full name" required><input value={edit.full_name || ''} onChange={(e) => setEdit({ ...edit, full_name: e.target.value })} /></Field>
            <Field label="Username (for login)" required><input value={edit.username || ''} disabled={!!edit.id} onChange={(e) => setEdit({ ...edit, username: e.target.value.toLowerCase().replace(/\s/g, '') })} /></Field>
            <Field label="Mobile"><input value={edit.phone || ''} onChange={(e) => setEdit({ ...edit, phone: e.target.value })} /></Field>
            <Field label="Role" required>
              <select value={edit.role} onChange={(e) => setEdit({ ...edit, role: e.target.value, _custom: false, _perms: roleDefaults(e.target.value) })}>
                {(edit.id && !assignable.find(r => r.role === edit.role) ? roles : assignable).map(r => <option key={r.role} value={r.role}>{r.label}</option>)}
              </select>
            </Field>
            {isSuper && edit.role !== 'SUPER_ADMIN' && <Field label="Shop" required>
              <select value={edit.shop_id || ''} onChange={(e) => setEdit({ ...edit, shop_id: e.target.value })}>
                <option value="">-- select shop --</option>{shops.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>}
            <Field label={edit.id ? 'New password (blank = keep)' : 'Password'} required={!edit.id} hint="Minimum 6 characters">
              <input type="password" value={edit.password || ''} onChange={(e) => setEdit({ ...edit, password: e.target.value })} /></Field>
            <Field label="Max discount without approval (%)" hint={`Blank = shop default (${shop?.default_max_discount ?? 10}%)`}>
              <input type="number" min="0" max="100" value={edit.max_discount_pct ?? ''} onChange={(e) => setEdit({ ...edit, max_discount_pct: e.target.value })} /></Field>
            {(edit._perms || []).includes('approve_discount') && <Field label={`Approval PIN ${edit.has_pin ? '(set – type to change)' : ''}`} hint="4+ digits, used at the counter to approve discounts">
              <input type="password" inputMode="numeric" value={edit.approval_pin || ''} onChange={(e) => setEdit({ ...edit, approval_pin: e.target.value.replace(/\D/g, '') })} /></Field>}
          </div>
          {isSuper && edit.role === 'SHOP_ADMIN' && (
            <Field label="Other stores this owner can open (many stores in one account)">
              <div className="chips">{shops.filter(s => s.id !== edit.shop_id).map(s => (
                <button key={s.id} type="button" className={`chip ${edit.extra_shop_ids?.includes(s.id) ? 'on' : ''}`}
                  onClick={() => setEdit({ ...edit, extra_shop_ids: edit.extra_shop_ids?.includes(s.id) ? edit.extra_shop_ids.filter(x => x !== s.id) : [...(edit.extra_shop_ids || []), s.id] })}>{s.name}</button>
              ))}</div>
            </Field>
          )}
          {edit.role !== 'SUPER_ADMIN' && <>
            <h4>What this person can see and do {edit._custom ? <Badge color="blue">custom</Badge> : <span className="muted small">(role defaults)</span>}
              {edit._custom && <button className="btn small ghost" onClick={() => setEdit({ ...edit, _custom: false, _perms: roleDefaults(edit.role) })}>Reset to role</button>}</h4>
            <div className="perm-grid">
              {GROUPS.map(([g, perms]) => (
                <div key={g}><b>{g}</b>{perms.map(p => (
                  <label key={p} className="check"><input type="checkbox" checked={(edit._perms || []).includes(p)} onChange={() => togglePerm(p)} /> {allPerms[p] || p}</label>
                ))}</div>
              ))}
            </div>
            <p className="muted small">Tip: untick "See profit & purchase rates" to hide profit; untick "Give discount" to stop discount changes; "Change bill date" stays off to keep the bill date locked.</p>
          </>}
          <label className="check"><input type="checkbox" checked={edit.is_active !== false} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /> Active (can login)</label>
        </Modal>
      )}
    </div>
  )
}
