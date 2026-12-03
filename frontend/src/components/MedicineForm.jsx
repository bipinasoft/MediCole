import { useEffect, useState } from 'react'
import { api } from '../api'
import { Field, Modal, useToast } from './ui'

const DEFAULT = { name: '', generic_name: '', manufacturer: '', dosage_form: 'Tablet', strength: '', schedule: 'OTC',
  hsn_code: '3004', gst_rate: 5, barcode: '', pack_label: 'Strip', units_per_pack: 10, rack_location: '',
  reorder_level: 5, is_cold_chain: false, is_active: true, notes: '' }

export default function MedicineForm({ initial, onClose, onSaved }) {
  const toast = useToast()
  const [f, setF] = useState({ ...DEFAULT, ...(initial || {}) })
  const [meta, setMeta] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api.get('/api/medicines/meta').then(setMeta).catch(() => {}) }, [])
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  const save = async () => {
    if (!f.name.trim()) return toast.warn('Enter medicine name')
    setBusy(true)
    const body = { ...f, gst_rate: +f.gst_rate, units_per_pack: +f.units_per_pack || 1, reorder_level: +f.reorder_level || 0 }
    ;['id', 'batches', 'stock_units', 'requires_rx', 'low_stock', 'shop_id', 'created_at', 'updated_at', 'server_updated_at',
      'is_deleted', 'sync_pending', 'matched_batch_id'].forEach(k => delete body[k])
    try {
      const m = f.id ? await api.put(`/api/medicines/${f.id}`, body) : await api.post('/api/medicines', body)
      toast.ok('Medicine saved')
      onSaved?.(m)
    } catch (e) { toast.error(e.message) }
    setBusy(false)
  }

  return (
    <Modal title={f.id ? 'Edit medicine' : 'Add new medicine'} onClose={onClose} wide
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy} onClick={save}>Save</button></>}>
      <div className="grid3">
        <Field label="Medicine (brand) name" required><input autoFocus value={f.name} onChange={set('name')} placeholder="e.g. Dolo 650" /></Field>
        <Field label="Composition / generic"><input value={f.generic_name} onChange={set('generic_name')} placeholder="e.g. Paracetamol 650mg" /></Field>
        <Field label="Company"><input value={f.manufacturer} onChange={set('manufacturer')} /></Field>
        <Field label="Barcode" hint="Scan the pack barcode here"><input value={f.barcode || ''} onChange={set('barcode')} /></Field>
        <Field label="Type">
          <select value={f.dosage_form} onChange={set('dosage_form')}>{(meta?.dosage_forms || [f.dosage_form]).map(d => <option key={d}>{d}</option>)}</select>
        </Field>
        <Field label="Schedule (prescription rule)" hint={meta?.schedules?.[f.schedule]}>
          <select value={f.schedule} onChange={set('schedule')}>
            {Object.keys(meta?.schedules || { OTC: 1, G: 1, H: 1, H1: 1, X: 1, NDPS: 1 }).map(s => <option key={s} value={s}>{s}</option>)}
          </select>
        </Field>
        <Field label="Pack type"><select value={f.pack_label} onChange={set('pack_label')}>
          {['Strip', 'Bottle', 'Tube', 'Box', 'Vial', 'Ampoule', 'Sachet', 'Piece', 'Jar', 'Packet'].map(p => <option key={p}>{p}</option>)}</select></Field>
        <Field label="Units in one pack" hint="Tablets per strip (for loose sale). 1 for bottles/tubes"><input type="number" min="1" value={f.units_per_pack} onChange={set('units_per_pack')} /></Field>
        <Field label="GST %"><select value={f.gst_rate} onChange={set('gst_rate')}>{(meta?.gst_rates || [0, 5, 12, 18, 28]).map(g => <option key={g} value={g}>{g}%</option>)}</select></Field>
        <Field label="HSN code"><input value={f.hsn_code || ''} onChange={set('hsn_code')} /></Field>
        <Field label="Rack / shelf"><input value={f.rack_location || ''} onChange={set('rack_location')} /></Field>
        <Field label="Reorder level (packs)" hint="Alert when stock goes below this"><input type="number" min="0" value={f.reorder_level} onChange={set('reorder_level')} /></Field>
        <Field label="Strength"><input value={f.strength || ''} onChange={set('strength')} /></Field>
      </div>
      <div className="row-gap">
        <label className="check"><input type="checkbox" checked={!!f.is_cold_chain} onChange={set('is_cold_chain')} /> Keep in fridge (2–8 °C)</label>
        <label className="check"><input type="checkbox" checked={!!f.is_active} onChange={set('is_active')} /> Active</label>
      </div>
    </Modal>
  )
}
