import { useEffect, useState } from 'react'
import { api, qs } from '../api'
import { useAuth } from '../auth'
import MedicineForm from '../components/MedicineForm'
import { Badge, ExpiryBadge, Loading, Modal, useToast } from '../components/ui'
import { SCHEDULE_COLORS, fmtExpiry, inr, unitsDisplay } from '../utils'

export default function Medicines() {
  const { can } = useAuth()
  const [ready, setReady] = useState(false)
  const [imp, setImp] = useState(false)
  const [q, setQ] = useState('')
  const [schedule, setSchedule] = useState('')
  const [data, setData] = useState(null)
  const [edit, setEdit] = useState(null)
  const [view, setView] = useState(null)
  const [page, setPage] = useState(0)

  const load = () => api.get('/api/medicines' + qs({ q, schedule, limit: 50, offset: page * 50 })).then(setData)
  useEffect(() => { const t = setTimeout(load, 300); return () => clearTimeout(t) }, [q, schedule, page]) // eslint-disable-line

  return (
    <div className="card">
      <div className="head-row">
        <h2>💊 Medicines</h2>
        {can('medicines') && <div className="inline">
          <button className="btn" onClick={() => setReady(true)}>📋 Ready medicine list</button>
          <button className="btn" onClick={() => setImp(true)}>⬆ Import CSV / Excel</button>
          <button className="btn primary" onClick={() => setEdit({})}>+ Add medicine</button></div>}
      </div>
      <div className="filters">
        <input placeholder="Search name, composition, company or scan barcode" value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} autoFocus />
        <select value={schedule} onChange={(e) => setSchedule(e.target.value)}>
          <option value="">All schedules</option>{['OTC', 'G', 'H', 'H1', 'X', 'NDPS'].map(s => <option key={s}>{s}</option>)}
        </select>
      </div>
      {!data ? <Loading /> : <>
        <table className="tbl">
          <thead><tr><th>Medicine</th><th>Company</th><th>Schedule</th><th>Pack</th><th>GST</th><th className="r">Stock</th><th>Barcode</th><th></th></tr></thead>
          <tbody>{data.items.map(m => (
            <tr key={m.id} className={!m.is_active ? 'muted' : ''}>
              <td><b>{m.name}</b>{m.is_cold_chain && ' ❄️'}<div className="muted small">{m.generic_name}</div></td>
              <td>{m.manufacturer}</td>
              <td><Badge color={SCHEDULE_COLORS[m.schedule]}>{m.schedule}</Badge></td>
              <td>{m.pack_label} of {m.units_per_pack}</td><td>{m.gst_rate}%</td>
              <td className={`r ${m.low_stock ? 'red-t' : ''}`}>{unitsDisplay(m.stock_units, m.units_per_pack, m.pack_label)}</td>
              <td className="small">{m.barcode}</td>
              <td className="nowrap">
                <button className="btn small ghost" onClick={() => api.get(`/api/medicines/${m.id}`).then(setView)}>Batches</button>
                {can('medicines') && <button className="btn small ghost" onClick={() => setEdit(m)}>Edit</button>}
              </td>
            </tr>
          ))}</tbody>
        </table>
        <div className="bar-end">
          <span className="muted">{data.total} medicines</span>
          <button className="btn small" disabled={page === 0} onClick={() => setPage(p => p - 1)}>◀ Prev</button>
          <button className="btn small" disabled={(page + 1) * 50 >= data.total} onClick={() => setPage(p => p + 1)}>Next ▶</button>
        </div>
      </>}
      {ready && <ReadyList onClose={() => { setReady(false); load() }} />}
      {imp && <ImportModal onClose={() => { setImp(false); load() }} />}
      {edit && <MedicineForm initial={edit.id ? edit : null} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load() }} />}
      {view && (
        <Modal title={`${view.name} – batches`} onClose={() => setView(null)} wide>
          <table className="tbl compact">
            <thead><tr><th>Batch</th><th>Expiry</th><th>Status</th><th className="r">Qty</th><th className="r">MRP</th><th className="r">Purchase</th></tr></thead>
            <tbody>{view.batches.map(b => (
              <tr key={b.id}><td>{b.batch_no}</td><td>{fmtExpiry(b.expiry_date)}</td><td><ExpiryBadge status={b.expiry_status} days={b.days_left} /></td>
                <td className="r">{unitsDisplay(b.qty_units, view.units_per_pack, view.pack_label)}</td><td className="r">{inr(b.mrp)}</td><td className="r">{inr(b.purchase_rate)}</td></tr>
            ))}</tbody>
          </table>
        </Modal>
      )}
    </div>
  )
}


function ReadyList({ onClose }) {
  const toast = useToast()
  const [q, setQ] = useState('')
  const [rows, setRows] = useState(null)
  const [sel, setSel] = useState([])
  const load = () => api.get('/api/catalog/ready' + qs({ q })).then(setRows)
  useEffect(() => { load() }, [q]) // eslint-disable-line
  const add = async (all) => {
    try {
      const r = await api.post('/api/catalog/ready/import', all ? {} : { names: sel })
      toast.ok(`${r.added} medicines added`); setSel([]); load()
    } catch (e) { toast.error(e.message) }
  }
  return (
    <Modal wide title="Ready medicine list" onClose={onClose} footer={<>
      <button className="btn" onClick={() => add(true)}>Add all</button>
      <button className="btn primary" disabled={!sel.length} onClick={() => add(false)}>Add selected ({sel.length})</button></>}>
      <p className="info">Common Indian medicines with composition, company, pack and GST (5%). Please check the schedule (H/H1) and GST on the pack before selling. MRP and batch are entered at Stock In.</p>
      <input placeholder="Search name or salt" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: '100%', marginBottom: 8 }} />
      {!rows ? <Loading /> : <table className="tbl compact"><thead><tr><th></th><th>Medicine</th><th>Composition</th><th>Company</th><th>Sch.</th><th>Pack</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.name} className={r.already_added ? 'muted' : ''}>
          <td>{r.already_added ? '✔' : <input type="checkbox" checked={sel.includes(r.name)} onChange={(e) => setSel(s => e.target.checked ? [...s, r.name] : s.filter(x => x !== r.name))} />}</td>
          <td><b>{r.name}</b></td><td className="small">{r.generic_name}</td><td>{r.manufacturer}</td><td><Badge color={SCHEDULE_COLORS[r.schedule]}>{r.schedule}</Badge></td><td>{r.pack_label} of {r.units_per_pack}</td></tr>)}</tbody></table>}
    </Modal>
  )
}

function ImportModal({ onClose }) {
  const toast = useToast()
  const [res, setRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const upload = async (file) => {
    if (!file) return
    setBusy(true)
    const fd = new FormData(); fd.append('file', file)
    try { setRes(await api.post('/api/catalog/import-medicines', fd)) } catch (e) { toast.error(e.message) }
    setBusy(false)
  }
  return (
    <Modal title="Import medicines (and opening stock)" onClose={onClose} footer={<button className="btn" onClick={onClose}>Close</button>}>
      <p>Upload a CSV or Excel file from your old software. First row must have column names like <b>Name, Composition, Company, Schedule, GST, HSN, Barcode, Units per pack, Rack, Reorder level</b>. Add <b>Batch, Expiry, Qty, MRP, Purchase rate</b> to load opening stock too.</p>
      <div className="inline">
        <label className="btn primary">{busy ? 'Importing…' : 'Choose file'}<input type="file" hidden accept=".csv,.xlsx,.txt" onChange={(e) => upload(e.target.files[0])} /></label>
        <button className="btn ghost" onClick={() => api.download('/api/catalog/import-template', 'medicine_import_template.csv')}>⬇ Download sample file</button>
      </div>
      {res && <div className="info">Added {res.created} · Updated {res.updated} · Stock rows {res.stock_rows}
        {res.errors?.length > 0 && <ul className="small red-t">{res.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>}</div>}
    </Modal>
  )
}
