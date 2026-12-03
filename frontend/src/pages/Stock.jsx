import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api, qs } from '../api'
import { useAuth } from '../auth'
import { ExpiryBadge, Field, Loading, Modal, useToast } from '../components/ui'
import { downloadCSV, fmtExpiry, inr, unitsDisplay } from '../utils'

export default function Stock() {
  const { can } = useAuth()
  const loc = useLocation()
  const [tab, setTab] = useState(new URLSearchParams(loc.search).get('low') ? 'low' : 'all')
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [rows, setRows] = useState(null)
  const [low, setLow] = useState(null)
  const [adj, setAdj] = useState(null)

  const load = () => {
    setRows(null)
    api.get('/api/stock/batches' + qs({ q, status })).then(setRows).catch(() => setRows([]))
  }
  useEffect(() => { const t = setTimeout(load, 300); return () => clearTimeout(t) }, [q, status]) // eslint-disable-line
  useEffect(() => { if (tab === 'low') api.get('/api/stock/alerts/low-stock').then(setLow) }, [tab])

  const totalMrp = (rows || []).reduce((s, r) => s + r.stock_value_mrp, 0)
  const totalCost = (rows || []).reduce((s, r) => s + r.stock_value_cost, 0)

  return (
    <div className="card">
      <div className="head-row">
        <h2>📊 Balance Stock</h2>
        <div className="tabs">
          <button className={tab === 'all' ? 'on' : ''} onClick={() => setTab('all')}>Batch-wise stock</button>
          <button className={tab === 'low' ? 'on' : ''} onClick={() => setTab('low')}>Low stock / Reorder</button>
        </div>
      </div>
      {tab === 'all' ? <>
        <div className="filters">
          <input placeholder="Search medicine, composition, batch or scan barcode" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option><option value="EXPIRED">Expired</option><option value="CRITICAL">Sell first</option>
            <option value="WARNING">Expiring soon</option><option value="OK">OK</option>
          </select>
          <button className="btn" onClick={() => downloadCSV('stock.csv', rows || [], [
            { key: 'medicine_name', label: 'Medicine' }, { key: 'batch_no', label: 'Batch' }, { key: 'expiry_date', label: 'Expiry' },
            { key: 'qty_display', label: 'Qty' }, { key: 'qty_units', label: 'Units' }, { key: 'mrp', label: 'MRP' },
            { key: 'stock_value_mrp', label: 'Value (MRP)' }, { key: 'stock_value_cost', label: 'Value (Cost)' }])}>⬇ Excel/CSV</button>
        </div>
        <p className="muted">Stock value: <b>{inr(totalMrp)}</b> at MRP{can('reports') && <> · <b>{inr(totalCost)}</b> at cost</>} · {rows?.length || 0} batches</p>
        {!rows ? <Loading /> : (
          <table className="tbl">
            <thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th>Status</th><th className="r">Stock</th><th className="r">MRP</th><th>Rack</th>{can('stock_adjust') && <th></th>}</tr></thead>
            <tbody>{rows.map(r => (
              <tr key={r.batch_id} className={r.expiry_status === 'EXPIRED' ? 'row-red' : r.expiry_status === 'CRITICAL' ? 'row-orange' : ''}>
                <td><b>{r.medicine_name}</b><div className="muted small">{r.generic_name}</div></td>
                <td>{r.batch_no}</td><td>{fmtExpiry(r.expiry_date)}</td>
                <td><ExpiryBadge status={r.expiry_status} days={r.days_left} /></td>
                <td className="r">{unitsDisplay(r.qty_units, r.units_per_pack, r.pack_label)}</td>
                <td className="r">{inr(r.mrp)}</td><td>{r.rack_location}</td>
                {can('stock_adjust') && <td><button className="btn small ghost" onClick={() => setAdj(r)}>Adjust</button></td>}
              </tr>
            ))}</tbody>
          </table>
        )}
      </> : (!low ? <Loading /> : <>
        <button className="btn" onClick={() => downloadCSV('reorder-list.csv', low)}>⬇ Download order list</button>
        <table className="tbl">
          <thead><tr><th>Medicine</th><th>Company</th><th className="r">In stock</th><th className="r">Reorder level</th><th className="r">Suggested order</th></tr></thead>
          <tbody>{low.map(r => (
            <tr key={r.medicine_id}><td><b>{r.medicine_name}</b></td><td>{r.manufacturer}</td>
              <td className={`r ${r.stock_units === 0 ? 'red-t' : ''}`}>{r.stock_display || 0}</td><td className="r">{r.reorder_level} {r.pack_label}</td>
              <td className="r"><b>{r.suggested_order_packs} {r.pack_label}</b></td></tr>
          ))}</tbody>
        </table>
      </>)}
      {adj && <AdjustModal row={adj} onClose={() => setAdj(null)} onDone={() => { setAdj(null); load() }} />}
    </div>
  )
}

function AdjustModal({ row, onClose, onDone }) {
  const toast = useToast()
  const [f, setF] = useState({ direction: '-', packs: 0, units: 0, reason: 'ADJUSTMENT', note: '' })
  const save = async () => {
    const qty = ((+f.packs || 0) * row.units_per_pack + (+f.units || 0)) * (f.direction === '-' ? -1 : 1)
    if (!qty) return toast.warn('Enter quantity')
    try {
      await api.post('/api/stock/adjust', { batch_id: row.batch_id, qty_units: qty, reason: f.reason, note: f.note })
      toast.ok('Stock updated'); onDone()
    } catch (e) { toast.error(e.message) }
  }
  return (
    <Modal title={`Adjust stock – ${row.medicine_name} (${row.batch_no})`} onClose={onClose}
      footer={<button className="btn primary" onClick={save}>Save</button>}>
      <p>Current stock: <b>{unitsDisplay(row.qty_units, row.units_per_pack, row.pack_label)}</b></p>
      <div className="grid2">
        <Field label="Reason"><select value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value, direction: e.target.value === 'ADJUSTMENT' ? f.direction : '-' })}>
          <option value="ADJUSTMENT">Stock count correction</option><option value="DAMAGE">Damaged / broken</option>
          <option value="EXPIRY_WRITE_OFF">Expired – write off</option><option value="PURCHASE_RETURN">Returned to supplier</option></select></Field>
        <Field label="Add or remove"><select value={f.direction} disabled={f.reason !== 'ADJUSTMENT'} onChange={(e) => setF({ ...f, direction: e.target.value })}>
          <option value="-">Remove (−)</option><option value="+">Add (+)</option></select></Field>
        <Field label={`${row.pack_label || 'Packs'}`}><input type="number" min="0" value={f.packs} onChange={(e) => setF({ ...f, packs: e.target.value })} /></Field>
        {row.units_per_pack > 1 && <Field label="Loose units"><input type="number" min="0" value={f.units} onChange={(e) => setF({ ...f, units: e.target.value })} /></Field>}
      </div>
      <Field label="Note"><input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
    </Modal>
  )
}
