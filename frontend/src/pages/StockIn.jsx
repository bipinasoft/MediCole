import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import MedicineForm from '../components/MedicineForm'
import ScanBox from '../components/ScanBox'
import { Badge, Field, Modal, useToast } from '../components/ui'
import { fmtDate, inr, parseExpiry, todayISO } from '../utils'

const GST_OPTS = [0, 5, 12, 18, 28]

function margin(r) {
  const qty = +r.qty_packs || 0, free = +r.free_packs || 0, mrp = +r.mrp || 0
  if (!mrp || !(+r.purchase_rate >= 0)) return null
  let eff = (+r.purchase_rate || 0) * (1 - (+r.discount_pct || 0) / 100) * (1 + (+r.gst_rate || 0) / 100)
  if (qty > 0) eff = eff * qty / (qty + free)
  return Math.round((mrp - eff) / mrp * 1000) / 10
}

function MarginCell({ r }) {
  const m = margin(r)
  if (m === null) return <span className="muted">—</span>
  const prev = r.previous_margin_pct
  const diff = prev !== null && prev !== undefined ? Math.round((m - prev) * 10) / 10 : null
  return (
    <span title={prev !== null && prev !== undefined ? `Last time ${prev}%${r.previous_ptr ? ` (PTR ${r.previous_ptr})` : ''}` : 'First purchase'}>
      <b>{m}%</b>{' '}
      {diff !== null && diff !== 0 && <span className={diff > 0 ? 'green-t' : 'red-t'}>{diff > 0 ? '▲' : '▼'} {Math.abs(diff)}</span>}
    </span>
  )
}

export default function StockIn() {
  const toast = useToast()
  const { can, has } = useAuth()
  const scanRef = useRef(null)
  const fileRef = useRef(null)
  const showProfit = can('view_profit')
  const [suppliers, setSuppliers] = useState([])
  const [meds, setMeds] = useState([])
  const [caps, setCaps] = useState(null)
  const [head, setHead] = useState({ supplier_id: '', invoice_no: '', invoice_date: todayISO(), paid: false, is_opening_stock: false, purchase_order_id: null })
  const [rows, setRows] = useState([])
  const [newMed, setNewMed] = useState(null)
  const [newSup, setNewSup] = useState(false)
  const [busy, setBusy] = useState(false)
  const [reading, setReading] = useState(false)
  const [importInfo, setImportInfo] = useState(null)
  const [history, setHistory] = useState([])
  const [result, setResult] = useState(null)

  const loadSup = () => api.get('/api/suppliers').then(setSuppliers).catch(() => {})
  const loadHist = () => api.get('/api/stock/purchases').then(setHistory).catch(() => {})
  useEffect(() => {
    loadSup(); loadHist()
    api.get('/api/medicines?limit=500').then(d => setMeds(d.items)).catch(() => {})
    api.get('/api/purchase-import/capabilities').then(setCaps).catch(() => {})
    // Purchase order "Receive" -> prefill
    const po = localStorage.getItem('rn_receive_po')
    if (po) {
      localStorage.removeItem('rn_receive_po')
      const p = JSON.parse(po)
      setHead(h => ({ ...h, supplier_id: p.supplier_id || '', purchase_order_id: p.id }))
      setRows(p.items.map(it => ({ key: Math.random(), medicine_id: it.medicine_id, name: it.name, schedule: '', units_per_pack: 1,
        pack_label: it.pack_label, batch_no: '', expiry: '', qty_packs: it.qty_packs, free_packs: 0, loose_units: 0,
        purchase_rate: it.last_rate || '', mrp: '', gst_rate: 5, discount_pct: 0 })))
      toast.ok(`Receiving ${p.po_no}: enter batch, expiry and MRP from the bill`)
    }
  }, []) // eslint-disable-line

  const addRow = async (m, { gs1 } = {}) => {
    if (gs1?.batch) {
      const ex = rows.findIndex(r => r.medicine_id === m.id && r.batch_no.toUpperCase() === gs1.batch.toUpperCase())
      if (ex >= 0) { setRows(rs => rs.map((r, i) => i === ex ? { ...r, qty_packs: +r.qty_packs + 1 } : r)); return }
    }
    let last = null
    try { last = await api.get(`/api/stock/last-purchase/${m.id}`) } catch { /* none */ }
    setRows(rs => [...rs, {
      key: Math.random(), medicine_id: m.id, name: m.name, schedule: m.schedule, units_per_pack: m.units_per_pack,
      pack_label: m.pack_label, batch_no: gs1?.batch || '', expiry: gs1?.expiry ? gs1.expiry.slice(5, 7) + '/' + gs1.expiry.slice(2, 4) : '',
      mfg_date: gs1?.mfg || null, qty_packs: 1, free_packs: 0, loose_units: 0, purchase_rate: last?.purchase_rate ?? '',
      mrp: last?.mrp ?? '', gst_rate: last?.gst_rate ?? m.gst_rate ?? 5, discount_pct: 0,
      previous_margin_pct: last?.margin_pct ?? null, previous_ptr: last?.purchase_rate ?? null,
    }])
  }

  const upd = (key, patch) => setRows(rs => rs.map(r => r.key === key ? { ...r, ...patch } : r))

  const readBill = async (file) => {
    if (!file) return
    setReading(true); setImportInfo(null)
    const fd = new FormData()
    fd.append('file', file)
    if (head.supplier_id) fd.append('supplier_id', head.supplier_id)
    try {
      const res = await api.post('/api/purchase-import/parse', fd)
      setImportInfo(res)
      if (res.supplier && !head.supplier_id) setHead(h => ({ ...h, supplier_id: res.supplier.id }))
      if (res.invoice_no) setHead(h => ({ ...h, invoice_no: h.invoice_no || res.invoice_no }))
      if (res.invoice_date) setHead(h => ({ ...h, invoice_date: res.invoice_date }))
      setRows(rs => [...rs, ...res.rows.map(r => ({
        key: Math.random(), medicine_id: r.match?.medicine_id || null, name: r.match?.name || r.name, bill_name: r.name,
        match_score: r.match?.score, schedule: '', units_per_pack: r.units_per_pack || 1, pack_label: '',
        new_medicine: r.match ? null : { name: r.name, manufacturer: r.manufacturer, units_per_pack: r.units_per_pack || 1, hsn_code: r.hsn, gst_rate: r.gst ?? 5, barcode: r.barcode, pack_label: (r.units_per_pack || 1) > 1 ? 'Strip' : 'Piece', schedule: 'OTC' },
        batch_no: r.batch_no || '', expiry: r.expiry ? r.expiry.slice(5, 7) + '/' + r.expiry.slice(2, 4) : '',
        qty_packs: r.qty || 0, free_packs: r.free || 0, loose_units: 0, purchase_rate: r.ptr ?? '', mrp: r.mrp ?? '',
        gst_rate: r.gst ?? 5, discount_pct: r.disc || 0, hsn_code: r.hsn,
        previous_margin_pct: r.previous_margin_pct ?? null, previous_ptr: r.previous_ptr ?? null,
      }))])
      toast.ok(`${res.rows.length} items read from the bill. Please check and save.`)
      res.warnings?.forEach(w => toast.warn(w))
    } catch (e) { toast.error(e.message) }
    setReading(false)
    if (fileRef.current) fileRef.current.value = ''
  }

  const linkMedicine = (key, name) => {
    const m = meds.find(x => x.name.toLowerCase() === name.toLowerCase())
    if (m) upd(key, { medicine_id: m.id, name: m.name, new_medicine: null, units_per_pack: m.units_per_pack, gst_rate: m.gst_rate })
    else setRows(rs => rs.map(r => r.key === key ? { ...r, medicine_id: null, name, new_medicine: { ...(r.new_medicine || {}), name, units_per_pack: r.units_per_pack || 1, gst_rate: r.gst_rate } } : r))
  }

  const taxable = rows.reduce((s, r) => s + (+r.qty_packs || 0) * (+r.purchase_rate || 0) * (1 - (+r.discount_pct || 0) / 100), 0)
  const gst = rows.reduce((s, r) => s + (+r.qty_packs || 0) * (+r.purchase_rate || 0) * (1 - (+r.discount_pct || 0) / 100) * (+r.gst_rate || 0) / 100, 0)

  const save = async () => {
    if (!rows.length) return toast.warn('Scan medicines or upload the bill')
    const items = []
    for (const r of rows) {
      const exp = parseExpiry(r.expiry)
      if (!r.medicine_id && !r.new_medicine) return toast.warn(`${r.name}: choose the medicine`)
      if (!r.batch_no.trim()) return toast.warn(`${r.name}: enter batch number`)
      if (!exp) return toast.warn(`${r.name}: enter expiry like 11/27`)
      if (!(+r.mrp > 0)) return toast.warn(`${r.name}: enter MRP`)
      items.push({ medicine_id: r.medicine_id, new_medicine: r.medicine_id ? null : { ...r.new_medicine, units_per_pack: +r.units_per_pack || 1, gst_rate: +r.gst_rate },
        batch_no: r.batch_no, expiry_date: exp, mfg_date: r.mfg_date || null, hsn_code: r.hsn_code || null,
        qty_packs: +r.qty_packs || 0, free_packs: +r.free_packs || 0, loose_units: +r.loose_units || 0,
        purchase_rate: +r.purchase_rate || 0, mrp: +r.mrp, gst_rate: +r.gst_rate, discount_pct: +r.discount_pct || 0 })
    }
    if (!head.is_opening_stock && !head.supplier_id) return toast.warn('Select supplier (or tick Opening stock)')
    setBusy(true)
    try {
      const res = await api.post('/api/stock/purchases', { ...head, supplier_id: head.supplier_id || null, items })
      toast.ok(`Stock added – ${items.length} items, ${inr(res.purchase.total_amount)}`)
      res.warnings?.forEach(w => toast.warn(w))
      setResult(res)
      setRows([]); setImportInfo(null); setHead({ ...head, invoice_no: '', purchase_order_id: null }); loadHist()
      api.get('/api/medicines?limit=500').then(d => setMeds(d.items)).catch(() => {})
      scanRef.current?.focus()
    } catch (e) { toast.error(e.message) }
    setBusy(false)
  }

  const canImport = has('purchase_import')

  return (
    <div>
      <div className="card">
        <div className="head-row">
          <h2>📦 Stock In – Purchase entry</h2>
          {canImport && (
            <div className="inline">
              <label className={`btn primary ${reading ? 'disabled' : ''}`}>
                {reading ? '⏳ Reading bill…' : '📄 Upload distributor bill'}
                <input ref={fileRef} type="file" hidden accept=".csv,.tsv,.txt,.xlsx,.pdf,image/*"
                  capture={undefined} onChange={(e) => readBill(e.target.files[0])} disabled={reading} />
              </label>
              <span className="muted small">CSV / Excel / PDF{caps?.photo ? ' / photo' : ''} – batch, expiry, MRP, PTR & free qty fill in for you</span>
            </div>
          )}
        </div>
        <div className="grid4">
          <Field label="Supplier / distributor">
            <div className="inline">
              <select value={head.supplier_id} onChange={(e) => setHead({ ...head, supplier_id: e.target.value })} disabled={head.is_opening_stock}>
                <option value="">-- select --</option>
                {suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
              <button className="btn small" onClick={() => setNewSup(true)}>+ New</button>
            </div>
          </Field>
          <Field label="Supplier invoice no."><input value={head.invoice_no} onChange={(e) => setHead({ ...head, invoice_no: e.target.value })} /></Field>
          <Field label="Invoice date"><input type="date" value={head.invoice_date} onChange={(e) => setHead({ ...head, invoice_date: e.target.value })} /></Field>
          <div className="field">
            <label className="check"><input type="checkbox" checked={head.is_opening_stock} onChange={(e) => setHead({ ...head, is_opening_stock: e.target.checked, supplier_id: '' })} /> Opening stock</label>
            <label className="check"><input type="checkbox" checked={head.paid} onChange={(e) => setHead({ ...head, paid: e.target.checked })} /> Invoice paid</label>
          </div>
        </div>
        {importInfo && <div className="info">Read {importInfo.rows.length} items from the {importInfo.source.toUpperCase()} bill
          {importInfo.supplier_name_on_bill ? ` of ${importInfo.supplier_name_on_bill}` : ''}. Items in yellow are new medicines – check the name or pick the matching one.</div>}
        <ScanBox ref={scanRef} onPick={addRow} placeholder="Scan medicine barcode / QR (batch & expiry fill automatically) or type name…"
          onNotFound={(code, gs1) => setNewMed({ barcode: gs1?.ean13 || (/^\d+$/.test(code) ? code : ''), name: /^\d+$/.test(code) ? '' : code, _gs1: gs1 })} />
      </div>

      {rows.length > 0 && (
        <div className="card">
          <datalist id="medlist">{meds.map(m => <option key={m.id} value={m.name} />)}</datalist>
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>Medicine</th><th>Batch no.</th><th>Expiry (MM/YY)</th><th>Qty</th><th>Free</th><th>Loose</th>
                <th>PTR (rate)</th><th>MRP</th><th>GST %</th><th>Disc %</th>{showProfit && <th>Margin</th>}<th></th></tr></thead>
              <tbody>{rows.map(r => {
                const exp = parseExpiry(r.expiry)
                const days = exp ? Math.round((new Date(exp) - new Date()) / 86400000) : null
                return (
                  <tr key={r.key} className={`${days !== null && days < 90 ? 'row-orange' : ''} ${!r.medicine_id ? 'row-yellow' : ''}`}>
                    <td data-l="Medicine">
                      {r.bill_name || !r.medicine_id ? (
                        <input list="medlist" className="w200" value={r.name} onChange={(e) => linkMedicine(r.key, e.target.value)} />
                      ) : <b>{r.name}</b>}
                      {' '}{r.schedule && r.schedule !== 'OTC' && <Badge color="orange">{r.schedule}</Badge>}
                      {!r.medicine_id && <div className="small orange-t">New medicine · <input className="w40" type="number" min="1" value={r.units_per_pack}
                        onChange={(e) => upd(r.key, { units_per_pack: e.target.value })} title="Units per pack" /> per pack</div>}
                      {r.bill_name && r.medicine_id && r.bill_name !== r.name && <div className="small muted">Bill: {r.bill_name}</div>}
                    </td>
                    <td data-l="Batch"><input className="w100" value={r.batch_no} onChange={(e) => upd(r.key, { batch_no: e.target.value.toUpperCase() })} /></td>
                    <td data-l="Expiry"><input className="w80" value={r.expiry} placeholder="11/27" onChange={(e) => upd(r.key, { expiry: e.target.value })} />
                      {exp && <div className={`small ${days < 90 ? 'red-t' : 'muted'}`}>{fmtDate(exp)}</div>}</td>
                    <td data-l="Qty"><input className="w60" type="number" min="0" value={r.qty_packs} onChange={(e) => upd(r.key, { qty_packs: e.target.value })} /></td>
                    <td data-l="Free"><input className="w60" type="number" min="0" value={r.free_packs} onChange={(e) => upd(r.key, { free_packs: e.target.value })} /></td>
                    <td data-l="Loose"><input className="w60" type="number" min="0" value={r.loose_units} onChange={(e) => upd(r.key, { loose_units: e.target.value })} disabled={(+r.units_per_pack || 1) <= 1} /></td>
                    <td data-l="PTR"><input className="w80" type="number" min="0" step="0.01" value={r.purchase_rate} onChange={(e) => upd(r.key, { purchase_rate: e.target.value })} /></td>
                    <td data-l="MRP"><input className="w80" type="number" min="0" step="0.01" value={r.mrp} onChange={(e) => upd(r.key, { mrp: e.target.value })} /></td>
                    <td data-l="GST"><select value={r.gst_rate} onChange={(e) => upd(r.key, { gst_rate: e.target.value })}>{GST_OPTS.map(g => <option key={g} value={g}>{g}</option>)}</select></td>
                    <td data-l="Disc"><input className="w60" type="number" min="0" value={r.discount_pct} onChange={(e) => upd(r.key, { discount_pct: e.target.value })} /></td>
                    {showProfit && <td data-l="Margin" className="nowrap"><MarginCell r={r} /></td>}
                    <td><button className="btn ghost" onClick={() => setRows(rs => rs.filter(x => x.key !== r.key))}>🗑</button></td>
                  </tr>
                )
              })}</tbody>
            </table>
          </div>
          <div className="bar-end">
            <span>Taxable {inr(taxable)} · GST {inr(gst)} · <b>Bill total {inr(taxable + gst)}</b>
              {importInfo?.estimated_total ? <span className="muted"> (bill says ~{inr(importInfo.estimated_total)})</span> : null}</span>
            <button className="btn primary big" disabled={busy} onClick={save}>✔ Save stock</button>
          </div>
        </div>
      )}

      {result?.margins?.length > 0 && (
        <div className="card">
          <h3>Margin on this purchase</h3>
          <table className="tbl compact"><thead><tr><th>Medicine</th><th className="r">Margin now</th><th className="r">Last time</th><th className="r">Change</th></tr></thead>
            <tbody>{result.margins.map((m, i) => (
              <tr key={i}><td>{m.medicine_name}</td><td className="r">{m.margin_pct ?? '—'}%</td><td className="r">{m.previous_margin_pct ?? '—'}{m.previous_margin_pct !== null ? '%' : ''}</td>
                <td className={`r ${m.change > 0 ? 'green-t' : m.change < 0 ? 'red-t' : ''}`}>{m.change === null ? 'first time' : m.change > 0 ? `▲ ${m.change}` : m.change < 0 ? `▼ ${-m.change}` : 'same'}</td></tr>
            ))}</tbody></table>
          <button className="btn small ghost" onClick={() => setResult(null)}>Close</button>
        </div>
      )}

      <div className="card">
        <h3>Recent purchases</h3>
        <table className="tbl compact">
          <thead><tr><th>Date</th><th>Supplier</th><th>Invoice</th><th className="r">Amount</th><th>Paid</th></tr></thead>
          <tbody>{history.slice(0, 20).map(p => (
            <tr key={p.id}><td>{fmtDate(p.invoice_date)}</td><td>{p.supplier_name}</td><td>{p.invoice_no}</td><td className="r">{inr(p.total_amount)}</td><td>{p.paid ? '✔' : '—'}</td></tr>
          ))}</tbody>
        </table>
      </div>

      {newMed && <MedicineForm initial={newMed} onClose={() => setNewMed(null)}
        onSaved={(m) => { const g = newMed._gs1; setNewMed(null); setMeds(ms => [...ms, m]); addRow({ ...m, batches: [] }, { gs1: g }) }} />}
      {newSup && <SupplierQuick onClose={() => setNewSup(false)} onSaved={(s) => { setNewSup(false); loadSup(); setHead(h => ({ ...h, supplier_id: s.id })) }} />}
    </div>
  )
}

function SupplierQuick({ onClose, onSaved }) {
  const toast = useToast()
  const [f, setF] = useState({ name: '', phone: '', gstin: '', drug_license: '', address: '' })
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const save = async () => {
    try { onSaved(await api.post('/api/suppliers', f)) } catch (e) { toast.error(e.message) }
  }
  return (
    <Modal title="New supplier" onClose={onClose} footer={<button className="btn primary" onClick={save}>Save</button>}>
      <Field label="Name" required><input autoFocus value={f.name} onChange={set('name')} /></Field>
      <Field label="Phone / WhatsApp"><input value={f.phone} onChange={set('phone')} /></Field>
      <Field label="GSTIN"><input value={f.gstin} onChange={set('gstin')} /></Field>
      <Field label="Drug licence no."><input value={f.drug_license} onChange={set('drug_license')} /></Field>
      <Field label="Address"><input value={f.address} onChange={set('address')} /></Field>
    </Modal>
  )
}
