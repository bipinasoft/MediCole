import { useEffect, useState } from 'react'
import { api, getToken, getShopId, qs } from '../api'
import { useAuth } from '../auth'
import { buildDoseStickersHTML, printBill, printHTML } from '../components/printBill'
import { Badge, Field, Loading, Modal, useToast } from '../components/ui'
import { billWhatsAppText, fmtDateTime, fmtExpiry, inr, openWhatsApp, todayISO, unitsDisplay } from '../utils'

const STATUS_COLOR = { COMPLETED: 'green', PARTIAL_RETURN: 'yellow', RETURNED: 'orange', CANCELLED: 'red' }

export default function Bills() {
  const [f, setF] = useState({ date_from: todayISO(), date_to: todayISO(), q: '', only_credit: false })
  const [rows, setRows] = useState(null)
  const [open, setOpen] = useState(null)
  const load = () => { setRows(null); api.get('/api/sales' + qs({ ...f, only_credit: f.only_credit || '' })).then(setRows).catch(() => setRows([])) }
  useEffect(() => { const t = setTimeout(load, 300); return () => clearTimeout(t) }, [f]) // eslint-disable-line
  const total = (rows || []).filter(r => r.status !== 'CANCELLED').reduce((s, r) => s + r.net_amount, 0)

  return (
    <div className="card">
      <h2>📄 Bills, Reprint & Returns</h2>
      <div className="filters">
        <input type="date" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} />
        <input type="date" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} />
        <input placeholder="Bill no. / customer / mobile (searches all dates)" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
        <label className="check"><input type="checkbox" checked={f.only_credit} onChange={(e) => setF({ ...f, only_credit: e.target.checked })} /> Only credit (udhaar) due</label>
      </div>
      {!rows ? <Loading /> : <>
        <p className="muted">{rows.length} bills · Total {inr(total)}</p>
        <table className="tbl">
          <thead><tr><th>Bill no.</th><th>Date</th><th>Customer</th><th>Mode</th><th className="r">Amount</th><th className="r">Due</th><th>Status</th><th></th></tr></thead>
          <tbody>{rows.map(s => (
            <tr key={s.id}>
              <td><b>{s.bill_no}</b> {s.has_rx_items && <Badge color="red">Rx</Badge>}</td>
              <td>{fmtDateTime(s.bill_date)}</td><td>{s.customer_name}<div className="muted small">{s.customer_phone}</div></td>
              <td>{s.payment_mode}</td><td className="r">{inr(s.net_amount)}</td>
              <td className={`r ${s.net_amount - s.paid_amount > 0.01 ? 'red-t' : ''}`}>{s.net_amount - s.paid_amount > 0.01 ? inr(s.net_amount - s.paid_amount) : '—'}</td>
              <td><Badge color={STATUS_COLOR[s.status]}>{s.status.replace('_', ' ')}</Badge></td>
              <td><button className="btn small" onClick={() => api.get(`/api/sales/${s.id}`).then(setOpen)}>Open</button></td>
            </tr>
          ))}</tbody>
        </table>
      </>}
      {open && <BillModal sale={open} onClose={() => setOpen(null)} onChanged={(s) => { setOpen(s); load() }} />}
    </div>
  )
}

function BillModal({ sale, onClose, onChanged }) {
  const { shop, can } = useAuth()
  const toast = useToast()
  const [ret, setRet] = useState({})
  const [retMode, setRetMode] = useState(false)
  const [reason, setReason] = useState('')
  const [collect, setCollect] = useState('')
  const due = sale.net_amount - sale.paid_amount

  const doReturn = async () => {
    const items = Object.entries(ret).filter(([, v]) => +v > 0).map(([id, v]) => ({ sale_item_id: id, qty_units: +v }))
    if (!items.length) return toast.warn('Enter quantity to return')
    try {
      const r = await api.post(`/api/sales/${sale.id}/return`, { items, reason })
      toast.ok(`Return ${r.return.return_no} saved. Refund ${inr(r.return.amount)}`)
      setRetMode(false); setRet({}); onChanged(r.sale)
    } catch (e) { toast.error(e.message) }
  }
  const [cancelWhy, setCancelWhy] = useState(null)
  const doCancel = async () => {
    const why = (cancelWhy || '').trim()
    if (!why) return toast.warn('Enter reason')
    setCancelWhy(null)
    try { onChanged(await api.post(`/api/sales/${sale.id}/cancel`, { reason: why })); toast.ok('Bill cancelled, stock added back') } catch (e) { toast.error(e.message) }
  }
  const doCollect = async () => {
    try { await api.post('/api/credit/collect', { sale_id: sale.id, amount: +collect }); toast.ok('Payment received'); onChanged(await api.get(`/api/sales/${sale.id}`)) }
    catch (e) { toast.error(e.message) }
  }
  const openRx = async () => {
    const res = await fetch(`/api/prescriptions/${sale.prescription_id}/file`, { headers: { Authorization: `Bearer ${getToken()}`, ...(getShopId() ? { 'X-Shop-Id': getShopId() } : {}) } })
    if (!res.ok) return toast.error('Prescription file not found')
    window.open(URL.createObjectURL(await res.blob()), '_blank')
  }

  return (
    <Modal wide title={`Bill ${sale.bill_no}`} onClose={onClose} footer={<>
      {sale.prescription_id && <button className="btn" onClick={openRx}>📎 View prescription</button>}
      {can('sale_cancel') && sale.status === 'COMPLETED' && <button className="btn danger" onClick={() => setCancelWhy('')}>Cancel bill</button>}
      {can('sale_return') && !['CANCELLED', 'RETURNED'].includes(sale.status) && <button className="btn" onClick={() => setRetMode(!retMode)}>↩ Return items</button>}
      {sale.items.some(i => i.dose || i.dose_note) && <button className="btn" onClick={() => printHTML(buildDoseStickersHTML(sale, shop, localStorage.getItem('rn_sticker_size') || '50x25'))}>💊 Dose stickers</button>}
      <button className="btn wa" disabled={!sale.customer_phone} onClick={() => openWhatsApp(sale.customer_phone, billWhatsAppText(sale, shop))}>WhatsApp</button>
      <button className="btn primary" onClick={() => printBill(sale, shop, { duplicate: true })}>🖨 Reprint</button>
    </>}>
      <div className="grid3 small">
        <div>Date: <b>{fmtDateTime(sale.bill_date)}</b></div>
        <div>Customer: <b>{sale.customer_name || '—'}</b> {sale.customer_phone}</div>
        <div>Doctor: <b>{sale.doctor_name || '—'}</b></div>
        <div>Payment: <b>{sale.payment_mode}</b> {sale.payment_ref}</div>
        <div>Billed by: {sale.user_name}{sale.discount_approved_by ? ` · discount approved by ${sale.discount_approved_by}` : ''}</div>
        <div>Status: <Badge color={STATUS_COLOR[sale.status]}>{sale.status}</Badge></div>
      </div>
      <table className="tbl compact">
        <thead><tr><th>Medicine</th><th>Batch</th><th>Exp</th><th className="r">Qty</th><th className="r">Returned</th><th className="r">Amount</th>{retMode && <th>Return (units)</th>}</tr></thead>
        <tbody>{sale.items.map(i => (
          <tr key={i.id}><td>{i.medicine_name} {i.schedule !== 'OTC' && <Badge color="orange">{i.schedule}</Badge>}</td><td>{i.batch_no}</td><td>{fmtExpiry(i.expiry_date)}</td>
            <td className="r">{unitsDisplay(i.qty_units, i.units_per_pack, '')}</td><td className="r">{i.returned_units || ''}</td><td className="r">{inr(i.amount)}</td>
            {retMode && <td><input className="w80" type="number" min="0" max={i.qty_units - i.returned_units} value={ret[i.id] || ''}
              onChange={(e) => setRet({ ...ret, [i.id]: e.target.value })} placeholder={`max ${i.qty_units - i.returned_units}`} /></td>}
          </tr>
        ))}</tbody>
      </table>
      <div className="bar-end"><span>Net <b>{inr(sale.net_amount)}</b> · Paid {inr(sale.paid_amount)}</span></div>
      {retMode && <div className="inline"><input placeholder="Reason for return" value={reason} onChange={(e) => setReason(e.target.value)} />
        <button className="btn primary" onClick={doReturn}>Save return</button></div>}
      {due > 0.01 && sale.status !== 'CANCELLED' && (
        <div className="inline"><Field label={`Collect due amount (due ${inr(due)})`}><input type="number" value={collect} onChange={(e) => setCollect(e.target.value)} /></Field>
          <button className="btn primary" onClick={doCollect}>Receive</button></div>
      )}
      {cancelWhy !== null && <div className="inline"><input autoFocus placeholder="Reason for cancelling this bill" value={cancelWhy} onChange={(e) => setCancelWhy(e.target.value)} />
        <button className="btn danger" onClick={doCancel}>Confirm cancel</button><button className="btn" onClick={() => setCancelWhy(null)}>Back</button></div>}
      {sale.returns?.length > 0 && <p className="muted">Returns: {sale.returns.map(r => `${r.return_no} (${inr(r.amount)})`).join(', ')}</p>}
    </Modal>
  )
}
