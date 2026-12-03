import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { Badge, Loading, useToast } from '../components/ui'
import { fmtDateTime, openWhatsApp } from '../utils'

const COLORS = { NEW: 'red', ACCEPTED: 'blue', READY: 'orange', DELIVERED: 'green', CANCELLED: 'gray' }

export default function Orders() {
  const { shop, has } = useAuth()
  const toast = useToast()
  const nav = useNavigate()
  const [status, setStatus] = useState('')
  const [rows, setRows] = useState(null)
  const load = () => api.get('/api/orders' + (status ? `?status=${status}` : '')).then(setRows).catch(e => { toast.error(e.message); setRows([]) })
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t) }, [status]) // eslint-disable-line

  if (!has('online_orders')) return <div className="card"><h2>Online orders</h2><p>Online orders are in the Pro plan.</p></div>
  const base = shop.public_base_url || window.location.origin
  const link = `${base}/#/shop/${shop.code}`
  const setSt = async (o, st) => { try { await api.put(`/api/orders/${o.id}`, { status: st }); load() } catch (e) { toast.error(e.message) } }
  const msg = (o, st) => ({
    ACCEPTED: `Hello ${o.customer_name}, your order ${o.order_no} at ${shop.name} is accepted. We will update you when it is ready.`,
    READY: `Hello ${o.customer_name}, your order ${o.order_no} is ready${o.delivery_type === 'DELIVERY' ? ' and will be delivered soon' : ' for pickup'} at ${shop.name}.`,
  }[st] || `Hello ${o.customer_name}, regarding your order ${o.order_no} at ${shop.name}:`)

  return (
    <div className="card">
      <div className="head-row">
        <h2>🛍 Online orders</h2>
        <div className="inline">
          <select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option>{Object.keys(COLORS).map(s => <option key={s}>{s}</option>)}</select>
        </div>
      </div>
      {!shop.online_orders_enabled ? <p className="alert">Online orders are switched off. Turn them on in Settings → Online orders.</p> : (
        <p className="info">Customers order from this link (share it on WhatsApp / Google profile / print as QR): <b>{link}</b>{' '}
          <button className="btn small" onClick={() => { navigator.clipboard?.writeText(link); toast.ok('Link copied') }}>Copy</button>
          {!shop.public_base_url && <span className="small"> – set your public web address in Settings so customers outside the shop can open it.</span>}</p>
      )}
      {!rows ? <Loading /> : rows.length === 0 ? <p className="muted">No orders yet.</p> : (
        <table className="tbl">
          <thead><tr><th>Order</th><th>Customer</th><th>Medicines asked</th><th>Type</th><th>Status</th><th></th></tr></thead>
          <tbody>{rows.map(o => (
            <tr key={o.id} className={o.status === 'NEW' ? 'row-yellow' : ''}>
              <td><b>{o.order_no}</b><div className="small muted">{fmtDateTime(o.created_at)}</div></td>
              <td>{o.customer_name}<div className="small">{o.customer_phone}</div><div className="small muted">{o.address}</div></td>
              <td style={{ whiteSpace: 'pre-wrap', maxWidth: 320 }}>{o.items_text || '—'}
                {o.prescription_id && <div><button className="btn small ghost" onClick={() => api.openBlob(`/api/prescriptions/${o.prescription_id}/file`).catch(e => toast.error(e.message))}>📎 Prescription</button></div>}</td>
              <td>{o.delivery_type === 'DELIVERY' ? '🛵 Delivery' : '🏪 Pickup'}</td>
              <td><Badge color={COLORS[o.status]}>{o.status}</Badge></td>
              <td className="nowrap">
                {o.status === 'NEW' && <button className="btn small primary" onClick={() => { setSt(o, 'ACCEPTED'); openWhatsApp(o.customer_phone, msg(o, 'ACCEPTED')) }}>Accept</button>}
                {['NEW', 'ACCEPTED'].includes(o.status) && !o.sale_id && <button className="btn small" onClick={() => nav(`/billing?order=${o.id}`)}>Make bill</button>}
                {o.status === 'READY' && <button className="btn small" onClick={() => setSt(o, 'DELIVERED')}>Delivered</button>}
                <button className="btn small wa" onClick={() => openWhatsApp(o.customer_phone, msg(o, o.status))}>WhatsApp</button>
                {!['DELIVERED', 'CANCELLED'].includes(o.status) && <button className="btn small ghost" onClick={() => setSt(o, 'CANCELLED')}>Cancel</button>}
              </td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
  )
}
