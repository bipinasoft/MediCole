import { useEffect, useState } from 'react'
import { api, qs } from '../api'
import { useAuth } from '../auth'
import { buildLabelsHTML, printHTML } from '../components/printBill'
import { Field, Loading, useToast } from '../components/ui'
import { code128Svg, fmtExpiry, inr } from '../utils'

export default function Labels() {
  const { can, shop } = useAuth()
  const toast = useToast()
  const [q, setQ] = useState('')
  const [rows, setRows] = useState(null)
  const [sel, setSel] = useState({}) // key -> copies
  const [type, setType] = useState('barcode')
  const [size, setSize] = useState(localStorage.getItem('rn_label_size') || '38x25')

  const load = () => api.get('/api/stock/batches' + qs({ q, include_zero: false })).then(setRows).catch(() => setRows([]))
  useEffect(() => { const t = setTimeout(load, 300); return () => clearTimeout(t) }, [q]) // eslint-disable-line

  const [meds, setMeds] = useState({})
  useEffect(() => { api.get('/api/medicines?limit=500').then(d => setMeds(Object.fromEntries(d.items.map(m => [m.id, m])))).catch(() => {}) }, [])

  const assign = async () => {
    const ids = [...new Set((rows || []).filter(r => sel[r.batch_id] && !meds[r.medicine_id]?.barcode).map(r => r.medicine_id))]
    if (!ids.length) return toast.warn('Selected medicines already have barcodes')
    try {
      const r = await api.post('/api/catalog/assign-barcodes', { medicine_ids: ids })
      toast.ok(`${r.assigned} barcodes created`)
      const d = await api.get('/api/medicines?limit=500'); setMeds(Object.fromEntries(d.items.map(m => [m.id, m])))
    } catch (e) { toast.error(e.message) }
  }
  const print = () => {
    const labels = []
    ;(rows || []).forEach(r => {
      const n = +sel[r.batch_id] || 0
      const m = meds[r.medicine_id] || {}
      for (let i = 0; i < n; i++) labels.push({ name: r.medicine_name, generic_name: r.generic_name, barcode: m.barcode || '', mrp: r.mrp,
        batch_no: r.batch_no, expiry: fmtExpiry(r.expiry_date), rack: r.rack_location })
    })
    if (!labels.length) return toast.warn('Choose how many labels to print')
    if (type === 'barcode' && labels.some(l => !l.barcode)) return toast.warn('Some medicines have no barcode. Click "Create shop barcodes" first.')
    localStorage.setItem('rn_label_size', size)
    printHTML(buildLabelsHTML(labels, { type, size, shop }, code128Svg))
  }
  const count = Object.values(sel).reduce((a, b) => a + (+b || 0), 0)

  return (
    <div className="card">
      <div className="head-row">
        <h2>🏷 Barcode & shelf labels</h2>
        <div className="inline">
          <Field label="Label"><select value={type} onChange={(e) => setType(e.target.value)}><option value="barcode">Barcode label (on pack)</option><option value="shelf">Shelf label (name, MRP, rack)</option></select></Field>
          <Field label="Size (mm)"><select value={size} onChange={(e) => setSize(e.target.value)}>{['38x25', '50x25', '50x30', '65x38', '100x50'].map(s => <option key={s}>{s}</option>)}</select></Field>
          {can('medicines') && <button className="btn" onClick={assign}>Create shop barcodes</button>}
          <button className="btn primary" onClick={print}>🖨 Print {count || ''} labels</button>
        </div>
      </div>
      <p className="muted">Medicines without a company barcode get a shop barcode (starting with 2). Print and stick it – then scanning works for billing too. Use a label printer (TSC, Zebra, TVS) with the matching label size.</p>
      <div className="filters"><input placeholder="Search medicine or batch" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      {!rows ? <Loading /> : (
        <table className="tbl compact"><thead><tr><th>Copies</th><th>Medicine</th><th>Barcode</th><th>Batch</th><th>Expiry</th><th className="r">MRP</th><th>Rack</th><th>Stock</th></tr></thead>
          <tbody>{rows.map(r => {
            const m = meds[r.medicine_id] || {}
            return (
              <tr key={r.batch_id}>
                <td><input className="w60" type="number" min="0" value={sel[r.batch_id] || ''} placeholder="0" onChange={(e) => setSel({ ...sel, [r.batch_id]: e.target.value })} />
                  <button className="btn small ghost" onClick={() => setSel({ ...sel, [r.batch_id]: Math.ceil(r.qty_units / (r.units_per_pack || 1)) })}>= stock</button></td>
                <td><b>{r.medicine_name}</b></td><td className="small">{m.barcode || <span className="orange-t">none</span>}</td>
                <td>{r.batch_no}</td><td>{fmtExpiry(r.expiry_date)}</td><td className="r">{inr(r.mrp)}</td><td>{r.rack_location}</td><td>{r.qty_display}</td>
              </tr>
            )
          })}</tbody></table>
      )}
    </div>
  )
}
