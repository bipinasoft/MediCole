import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { Badge, Field, Modal, useToast } from '../components/ui'
import { inr } from '../utils'
import { ShopFields } from './Settings'

export default function Shops() {
  const { selectShop } = useAuth()
  const nav = useNavigate()
  const toast = useToast()
  const [shops, setShops] = useState([])
  const [edit, setEdit] = useState(null)
  const [keyView, setKeyView] = useState(null)
  const load = () => api.get('/api/shops').then(setShops).catch(e => toast.error(e.message))
  useEffect(() => { load() }, []) // eslint-disable-line

  const save = async () => {
    try {
      const body = { ...edit }
      ;['id', 'created_at', 'updated_at', 'server_updated_at', 'is_deleted', 'sync_pending', 'user_count', 'today_sales', 'device_count', 'sync_key']
        .forEach(k => delete body[k])
      Object.keys(body).forEach(k => { if (body[k] === '') body[k] = null })
      if (edit.id) await api.put(`/api/shops/${edit.id}`, body)
      else { const s = await api.post('/api/shops', body); setKeyView(s) }
      toast.ok('Shop saved'); setEdit(null); load()
    } catch (e) { toast.error(e.message) }
  }
  const open = async (s) => { await selectShop(s.id); nav('/dashboard') }
  const showKey = async (s) => setKeyView(await api.get(`/api/shops/${s.id}`))
  const regen = async () => {
    const r = await api.post(`/api/shops/${keyView.id}/regenerate-sync-key`)
    setKeyView({ ...keyView, sync_key: r.sync_key }); toast.warn('New key created. Old desktop installs must be set up again.')
  }

  return (
    <div className="card">
      <div className="head-row">
        <h2>🏪 Medical shops</h2>
        <button className="btn primary" onClick={() => setEdit({ print_format: 'thermal', expiry_alert_days: 90, near_expiry_days: 30, block_expired_sale: true, allow_loose_sale: true, is_active: true, plan: 'BASIC' })}>+ Onboard new shop</button>
      </div>
      <table className="tbl">
        <thead><tr><th>Shop</th><th>Code</th><th>Plan</th><th>City</th><th>Drug licence</th><th className="r">Users</th><th className="r">Today's sale</th><th>Status</th><th></th></tr></thead>
        <tbody>{shops.map(s => (
          <tr key={s.id}>
            <td><b>{s.name}</b><div className="muted small">{s.owner_name} {s.phone}</div></td><td>{s.code}</td><td><Badge color={s.plan === 'FREE' ? 'gray' : s.plan === 'BASIC' ? 'blue' : 'purple'}>{s.plan || 'PRO'}</Badge></td><td>{s.city}</td>
            <td className="small">{s.drug_license_20}</td><td className="r">{s.user_count}</td><td className="r">{inr(s.today_sales)}</td>
            <td>{s.is_active ? <Badge color="green">Active</Badge> : <Badge color="red">Disabled</Badge>}</td>
            <td className="nowrap">
              <button className="btn small primary" onClick={() => open(s)}>Open</button>
              <button className="btn small ghost" onClick={() => setEdit(s)}>Edit</button>
              <button className="btn small ghost" onClick={() => showKey(s)}>Desktop key</button>
            </td>
          </tr>
        ))}</tbody>
      </table>

      {edit && (
        <Modal wide title={edit.id ? `Edit ${edit.name}` : 'Onboard a new medical shop'} onClose={() => setEdit(null)}
          footer={<button className="btn primary" onClick={save}>Save</button>}>
          <ShopFields f={edit} setF={setEdit} superAdmin />
          {!edit.id && <>
            <h4>First login for this shop (Shop Owner / Admin)</h4>
            <div className="grid3">
              <Field label="Owner full name"><input value={edit.admin_full_name || ''} onChange={(e) => setEdit({ ...edit, admin_full_name: e.target.value })} /></Field>
              <Field label="Username"><input value={edit.admin_username || ''} onChange={(e) => setEdit({ ...edit, admin_username: e.target.value.toLowerCase() })} /></Field>
              <Field label="Password"><input type="password" value={edit.admin_password || ''} onChange={(e) => setEdit({ ...edit, admin_password: e.target.value })} /></Field>
            </div>
          </>}
        </Modal>
      )}
      {keyView && (
        <Modal title={`Desktop setup details – ${keyView.name}`} onClose={() => setKeyView(null)}
          footer={<><button className="btn danger" onClick={regen}>Create new key</button><button className="btn primary" onClick={() => setKeyView(null)}>Close</button></>}>
          <p>Enter these on the shop's computer the first time the desktop app opens:</p>
          <table className="tbl compact"><tbody>
            <tr><td>Server address</td><td><b>{window.location.origin}</b></td></tr>
            <tr><td>Shop code</td><td><b>{keyView.code}</b></td></tr>
            <tr><td>Sync key</td><td><code className="key">{keyView.sync_key}</code></td></tr>
          </tbody></table>
          <p className="muted">Keep the sync key secret. Anyone with it can sync this shop's data.</p>
        </Modal>
      )}
    </div>
  )
}
