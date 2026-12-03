import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { buildDocHTML, printHTML } from '../components/printBill'
import { Badge, Loading, useToast } from '../components/ui'
import { fmtDate, inr, openWhatsApp } from '../utils'

const STATUS = { DRAFT: 'gray', SENT: 'blue', RECEIVED: 'green', CANCELLED: 'red' }

export default function PurchaseOrders() {
  const { shop } = useAuth()
  const toast = useToast()
  const nav = useNavigate()
  const [tab, setTab] = useState('suggest')
  const [suggest, setSuggest] = useState(null)
  const [pos, setPos] = useState([])
  const [suppliers, setSuppliers] = useState([])

  const load = () => {
    api.get('/api/stock/purchase-orders/suggest').then(s => setSuggest(s.map(g => ({ ...g, items: g.items.map(i => ({ ...i, keep: true })) })))).catch(() => setSuggest([]))
    api.get('/api/stock/purchase-orders').then(setPos).catch(() => {})
  }
  useEffect(() => { load(); api.get('/api/suppliers').then(setSuppliers).catch(() => {}) }, [])

  const text = (po) => [`*Purchase Order ${po.po_no || ''}*`, `From: ${shop.name}${shop.phone ? ' (' + shop.phone + ')' : ''}`, '',
    ...po.items.map((i, n) => `${n + 1}. ${i.name} – ${i.qty_packs} ${i.pack_label || ''}`), '', 'Please confirm availability & send the bill.'].join('\n')

  const doc = (po) => printHTML(buildDocHTML({ title: 'PURCHASE ORDER', shop, party: po.supplier_name || '', number: po.po_no, date: fmtDate(po.created_at),
    columns: [{ key: 'n', label: '#' }, { key: 'name', label: 'Medicine' }, { key: 'q', label: 'Qty', r: true }],
    rows: po.items.map((i, n) => ({ n: n + 1, name: i.name, q: `${i.qty_packs} ${i.pack_label || ''}` })) }))

  const create = async (g, send) => {
    const items = g.items.filter(i => i.keep && +i.qty_packs > 0).map(i => ({ medicine_id: i.medicine_id, qty_packs: +i.qty_packs, pack_label: i.pack_label, last_rate: i.last_rate }))
    if (!items.length) return toast.warn('Select at least one item')
    try {
      const po = await api.post('/api/stock/purchase-orders', { supplier_id: g.supplier_id, items, status: send ? 'SENT' : 'DRAFT' })
      toast.ok(`${po.po_no} created`)
      if (send) openWhatsApp(g.supplier_phone, text(po))
      load(); setTab('list')
    } catch (e) { toast.error(e.message) }
  }
  const setStatus = async (po, status) => {
    try { await api.put(`/api/stock/purchase-orders/${po.id}`, { status, items: [] }); load() } catch (e) { toast.error(e.message) }
  }
  const receive = (po) => { localStorage.setItem('rn_receive_po', JSON.stringify(po)); nav('/stock-in') }
  const updItem = (gi, ii, patch) => setSuggest(s => s.map((g, x) => x !== gi ? g : { ...g, items: g.items.map((it, y) => y !== ii ? it : { ...it, ...patch }) }))

  return (
    <div className="card">
      <div className="head-row">
        <h2>🛒 Purchase orders & reorder</h2>
        <div className="tabs">
          <button className={tab === 'suggest' ? 'on' : ''} onClick={() => setTab('suggest')}>Reorder suggestions</button>
          <button className={tab === 'list' ? 'on' : ''} onClick={() => setTab('list')}>Orders ({pos.length})</button>
        </div>
      </div>
      {tab === 'suggest' && (!suggest ? <Loading /> : suggest.length === 0 ? <p className="muted">No medicine is below its reorder level 👍 (set reorder levels in Medicines)</p> :
        suggest.map((g, gi) => (
          <div key={gi} className="party-block">
            <div className="head-row">
              <h3>{g.supplier_name} <small className="muted">{g.items.length} items</small></h3>
              <div className="inline">
                {!g.supplier_id && <select onChange={(e) => { const s = suppliers.find(x => x.id === e.target.value); setSuggest(ss => ss.map((x, i) => i === gi ? { ...x, supplier_id: s?.id, supplier_name: s?.name || x.supplier_name, supplier_phone: s?.phone } : x)) }}>
                  <option value="">Choose supplier…</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}
                <button className="btn small" onClick={() => create(g, false)}>Save draft</button>
                <button className="btn small wa" onClick={() => create(g, true)}>Create & WhatsApp</button>
              </div>
            </div>
            <table className="tbl compact"><thead><tr><th></th><th>Medicine</th><th>In stock</th><th>Order qty</th><th className="r">Last rate</th></tr></thead>
              <tbody>{g.items.map((it, ii) => (
                <tr key={it.medicine_id}><td><input type="checkbox" checked={it.keep} onChange={(e) => updItem(gi, ii, { keep: e.target.checked })} /></td>
                  <td>{it.name}</td><td className="red-t">{it.stock_display || 0}</td>
                  <td><input className="w60" type="number" min="0" value={it.qty_packs} onChange={(e) => updItem(gi, ii, { qty_packs: e.target.value })} /> {it.pack_label}</td>
                  <td className="r">{it.last_rate ? inr(it.last_rate) : '—'}</td></tr>
              ))}</tbody></table>
          </div>
        )))}
      {tab === 'list' && (
        <table className="tbl"><thead><tr><th>Date</th><th>PO no.</th><th>Supplier</th><th className="r">Items</th><th className="r">Approx.</th><th>Status</th><th></th></tr></thead>
          <tbody>{pos.map(po => (
            <tr key={po.id}><td>{fmtDate(po.created_at)}</td><td><b>{po.po_no}</b></td><td>{po.supplier_name || '—'}</td><td className="r">{po.items.length}</td>
              <td className="r">{po.expected_amount ? inr(po.expected_amount) : '—'}</td><td><Badge color={STATUS[po.status]}>{po.status}</Badge></td>
              <td className="nowrap">
                <button className="btn small ghost" onClick={() => doc(po)}>🖨</button>
                <button className="btn small ghost wa-t" onClick={() => { openWhatsApp(po.supplier_phone, text(po)); if (po.status === 'DRAFT') setStatus(po, 'SENT') }}>WhatsApp</button>
                {['DRAFT', 'SENT'].includes(po.status) && <button className="btn small primary" onClick={() => receive(po)}>Receive stock</button>}
                {['DRAFT', 'SENT'].includes(po.status) && <button className="btn small ghost" onClick={() => setStatus(po, 'CANCELLED')}>Cancel</button>}
              </td></tr>
          ))}</tbody></table>
      )}
    </div>
  )
}
