import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import ScanBox from '../components/ScanBox'
import { buildDoseStickersHTML, printBill, printHTML } from '../components/printBill'
import { Badge, ExpiryBadge, Field, Modal, useToast } from '../components/ui'
import { DOSE_NOTES, DOSE_PRESETS, RX, SCHEDULE_COLORS, billWhatsAppText, fmtExpiry, inr, openWhatsApp, todayISO, unitsDisplay } from '../utils'

const emptyCustomer = { customer_name: '', customer_phone: '', customer_address: '', customer_gstin: '',
  doctor_name: '', doctor_reg_no: '', doctor_address: '' }

function lineCalc(l) {
  const b = l.batches.find(x => x.id === l.batch_id)
  if (!b) return { unitRate: 0, units: 0, amount: 0 }
  const upp = Math.max(l.units_per_pack || 1, 1)
  const unitRate = (b.sale_rate || b.mrp) / upp
  const units = l.unit_type === 'PACK' ? l.qty * upp : l.qty
  return { unitRate, units, amount: unitRate * units * (1 - (l.discount_pct || 0) / 100), batch: b }
}

export default function Billing() {
  const { shop, can, has, user, profile } = useAuth()
  const toast = useToast()
  const loc = useLocation()
  const scanRef = useRef(null)
  const [lines, setLines] = useState([])
  const [cust, setCust] = useState(emptyCustomer)
  const [custInfo, setCustInfo] = useState(null) // from /customers/by-phone (points, last bills)
  const [rx, setRx] = useState(null)
  const [rxSeen, setRxSeen] = useState(false)
  const [billDisc, setBillDisc] = useState('')
  const [redeem, setRedeem] = useState('')
  const [billDate, setBillDate] = useState(todayISO())
  const [mode, setMode] = useState('CASH')
  const [received, setReceived] = useState('')
  const [payRef, setPayRef] = useState('')
  const [saving, setSaving] = useState(false)
  const [notFound, setNotFound] = useState(null)
  const [lastSale, setLastSale] = useState(null)
  const [showRx, setShowRx] = useState(false)
  const [doseFor, setDoseFor] = useState(null)
  const [approval, setApproval] = useState(null) // {message, resolve}
  const [expiredAsk, setExpiredAsk] = useState(null)
  const [orderId, setOrderId] = useState(null)
  const pos = localStorage.getItem('rn_pos_mode') === '1'
  const autoWa = localStorage.getItem('rn_auto_whatsapp') === '1'

  const focusScan = () => setTimeout(() => scanRef.current?.focus(), 0)
  const myLimit = can('give_discount') ? (user?.max_discount_pct ?? shop?.default_max_discount ?? 10) : 0

  // Online order -> bill (Orders page sends ?order=<id>)
  useEffect(() => {
    const id = new URLSearchParams(loc.search).get('order')
    if (!id) return
    api.get('/api/orders').then(list => {
      const o = list.find(x => x.id === id)
      if (o) {
        setOrderId(o.id)
        setCust(c => ({ ...c, customer_name: o.customer_name || '', customer_phone: o.customer_phone || '', customer_address: o.address || '' }))
        toast.ok(`Billing online order ${o.order_no}: ${o.items_text || 'see prescription'}`)
      }
    }).catch(() => {})
  }, [loc.search]) // eslint-disable-line

  const addMedicine = useCallback((m, { gs1 } = {}) => {
    const usable = (m.batches || []).filter(b => b.expiry_status !== 'EXPIRED' || !shop.block_expired_sale)
    if (!usable.length) {
      toast.error(m.batches?.length ? `${m.name}: only EXPIRED stock available – cannot sell` : `${m.name}: no stock`)
      return
    }
    let batch = usable[0] // FEFO – earliest expiry first
    if (m.matched_batch_id) batch = usable.find(b => b.id === m.matched_batch_id) || batch
    if (gs1?.batch) batch = usable.find(b => b.batch_no?.toUpperCase() === gs1.batch.toUpperCase()) || batch
    if (batch.expiry_status === 'EXPIRED') toast.error(`${m.name} batch ${batch.batch_no} is expired. Choose another batch or remove it.`)
    else if (batch.expiry_status === 'CRITICAL') toast.warn(`${m.name} batch ${batch.batch_no} expires in ${batch.days_left} days. Sell this batch first.`)
    setLines(ls => {
      const ex = ls.findIndex(l => l.medicine_id === m.id && l.batch_id === batch.id)
      if (ex >= 0) {
        const copy = [...ls]
        copy[ex] = { ...copy[ex], qty: copy[ex].qty + 1 }
        return copy
      }
      const loose = m.units_per_pack > 1 && shop.allow_loose_sale && localStorage.getItem('rn_default_loose') === '1'
      return [...ls, {
        key: Math.random(), medicine_id: m.id, name: m.name, generic_name: m.generic_name, schedule: m.schedule,
        units_per_pack: m.units_per_pack, pack_label: m.pack_label, rack: m.rack_location, batches: m.batches,
        batch_id: batch.id, qty: 1, unit_type: loose ? 'UNIT' : 'PACK', discount_pct: 0, stock_units: m.stock_units,
        dose: '', dose_note: '', refill_days: '',
      }]
    })
  }, [shop, toast])

  const update = (key, patch) => setLines(ls => ls.map(l => l.key === key ? { ...l, ...patch } : l))
  const remove = (key) => setLines(ls => ls.filter(l => l.key !== key))

  const pointValue = shop?.loyalty_point_value || 1
  const loyaltyOn = shop?.loyalty_enabled && has('loyalty')
  const totals = useMemo(() => {
    let gross = 0, amount = 0
    lines.forEach(l => {
      const c = lineCalc(l)
      if (c.batch) gross += c.batch.mrp / Math.max(l.units_per_pack || 1, 1) * c.units
      amount += c.amount
    })
    const disc = Math.min(+billDisc || 0, amount)
    const loyalty = loyaltyOn ? Math.min((+redeem || 0) * pointValue, amount - disc) : 0
    const net = Math.round(amount - disc - loyalty)
    const manualPct = gross ? ((gross - amount + disc) / gross) * 100 : 0
    return { gross, amount, disc, loyalty, net, saved: gross - net, manualPct }
  }, [lines, billDisc, redeem, loyaltyOn, pointValue])

  const rxItems = lines.filter(l => RX.includes(l.schedule))
  const needsRx = rxItems.length > 0
  const strictRx = lines.some(l => ['X', 'NDPS'].includes(l.schedule))
  const needsDocAddr = lines.some(l => ['H1', 'X', 'NDPS'].includes(l.schedule))
  const overLimit = totals.manualPct > myLimit + 0.01 || lines.some(l => +l.discount_pct > myLimit)

  const reset = () => {
    setLines([]); setCust(emptyCustomer); setCustInfo(null); setRx(null); setRxSeen(false); setBillDisc(''); setRedeem('')
    setMode('CASH'); setReceived(''); setPayRef(''); setBillDate(todayISO()); setOrderId(null); focusScan()
  }

  const lookupCustomer = async () => {
    if ((cust.customer_phone || '').length < 10) { setCustInfo(null); return }
    try {
      const c = await api.get(`/api/customers/by-phone/${cust.customer_phone}`)
      setCustInfo(c)
      if (c && !cust.customer_name) setCust(s => ({ ...s, customer_name: c.name, customer_address: c.address || '' }))
    } catch { /* ignore */ }
  }

  const askApproval = (message) => new Promise((resolve) => setApproval({ message, resolve }))
  const askExpired = (message) => new Promise((resolve) => setExpiredAsk({ message, resolve }))

  const save = async (print = true, extra = {}) => {
    if (!lines.length) return toast.warn('Scan or add a medicine first')
    if (needsRx && !can('rx_sale')) return toast.error('Prescription medicines must be billed by a Pharmacist')
    if (needsRx && (!cust.customer_name || !cust.doctor_name)) { setShowRx(true); return toast.warn('Enter patient and doctor name for Rx medicines') }
    if (needsRx && !rx && !rxSeen && !strictRx) { setShowRx(true); return toast.warn("Tick 'Prescription seen' or scan the prescription") }
    if (strictRx && !rx) { setShowRx(true); return toast.warn('Schedule X: prescription scan is mandatory') }
    setSaving(true)
    try {
      const payload = {
        ...cust, prescription_id: rx?.id || null, confirm_rx_checked: rxSeen,
        items: lines.map(l => ({ medicine_id: l.medicine_id, batch_id: l.batch_id, qty: +l.qty, unit_type: l.unit_type,
          discount_pct: +l.discount_pct || 0, dose: l.dose || null, dose_note: l.dose_note || null,
          refill_days: l.refill_days ? +l.refill_days : null })),
        bill_discount: +billDisc || 0, payment_mode: mode, payment_ref: payRef || null,
        paid_amount: mode === 'CREDIT' ? (+received || 0) : null,
        redeem_points: loyaltyOn ? (+redeem || 0) : 0,
        bill_date: billDate !== todayISO() ? billDate : null,
        customer_id: custInfo?.id || null, online_order_id: orderId,
        ...extra,
      }
      const sale = await api.post('/api/sales', payload)
      setLastSale(sale)
      toast.ok(`Bill ${sale.bill_no} saved – ${inr(sale.net_amount)}`)
      ;(sale.warnings || []).forEach(w => toast.error(w))
      if (print) printBill(sale, shop, { silent: pos && localStorage.getItem('rn_silent_print') === '1' })
      if (autoWa && sale.customer_phone) openWhatsApp(sale.customer_phone, billWhatsAppText(sale, shop))
      reset()
    } catch (e) {
      setSaving(false)
      if (e.message.startsWith('DISCOUNT_APPROVAL_REQUIRED')) {
        const ok = await askApproval(e.message.split(':').slice(1).join(':'))
        if (ok) return save(print, { ...extra, approver_username: ok.username, approver_secret: ok.secret })
        return
      }
      if (e.message.startsWith('EXPIRED_ALERT')) {
        const ok = await askExpired(e.message.replace('EXPIRED_ALERT: ', ''))
        if (ok) return save(print, { ...extra, allow_expired: true })
        return
      }
      toast.error(e.message)
    }
    setSaving(false)
  }

  useEffect(() => {
    const k = (e) => {
      if (approval || expiredAsk) return
      if (e.key === 'F9') { e.preventDefault(); save(false) }
      else if (e.key === 'F10') { e.preventDefault(); save(true) }
      else if (e.key === 'F8') { e.preventDefault(); reset() }
      else if (e.key === 'F7') { e.preventDefault(); setShowRx(true) }
      else if (e.altKey && ['1', '2', '3', '4'].includes(e.key)) { e.preventDefault(); setMode(['CASH', 'UPI', 'CARD', 'CREDIT'][+e.key - 1]) }
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  })

  const change = mode === 'CASH' && received ? (+received - totals.net) : null
  const canBackdate = can('change_bill_date') && (shop?.backdate_days || 0) > 0

  return (
    <div className={`billing ${pos ? 'pos' : ''}`}>
      <div className="bill-left">
        <div className="bill-bar">
          <ScanBox ref={scanRef} onPick={addMedicine} onNotFound={(code, gs1) => setNotFound({ code, gs1 })} />
          {pos && <Badge color="blue">POS</Badge>}
          {orderId && <Badge color="purple">Online order</Badge>}
        </div>

        <div className="cart">
          {lines.length === 0 ? (
            <div className="empty big">
              <div style={{ fontSize: 48 }}>🧾</div>
              <p>Scan the medicine barcode or type its name / salt.</p>
              <p className="muted hide-mobile">F10 Save & Print · F9 Save · F8 Clear · F7 Prescription · Alt+1 Cash · Alt+2 UPI · Alt+3 Card · Alt+4 Credit</p>
            </div>
          ) : (
            <table className="tbl cart-tbl">
              <thead><tr><th>#</th><th>Medicine</th><th>Batch / Expiry</th><th>Qty</th><th>Disc %</th><th className="r">Rate</th><th className="r">Amount</th><th></th></tr></thead>
              <tbody>
                {lines.map((l, i) => {
                  const c = lineCalc(l)
                  const b = c.batch
                  const avail = b ? b.qty_units : 0
                  const over = c.units > avail
                  return (
                    <tr key={l.key} className={`${b?.expiry_status === 'CRITICAL' ? 'row-orange' : ''} ${over || b?.expiry_status === 'EXPIRED' ? 'row-red' : ''}`}>
                      <td data-l="#">{i + 1}</td>
                      <td data-l="Medicine">
                        <b>{l.name}</b> {l.schedule !== 'OTC' && <Badge color={SCHEDULE_COLORS[l.schedule]}>{RX.includes(l.schedule) ? 'Rx ' : ''}{l.schedule}</Badge>}
                        <div className="muted small">{l.generic_name}{l.rack ? ` · Rack ${l.rack}` : ''}</div>
                        <button className="link small" onClick={() => setDoseFor(l)}>
                          💊 {l.dose || l.dose_note || l.refill_days ? `${l.dose} ${l.dose_note}${l.refill_days ? ` · refill ${l.refill_days}d` : ''}` : 'Dose / refill'}
                        </button>
                      </td>
                      <td data-l="Batch">
                        <select value={l.batch_id} onChange={(e) => update(l.key, { batch_id: e.target.value })}>
                          {l.batches.map(bt => (
                            <option key={bt.id} value={bt.id} disabled={bt.expiry_status === 'EXPIRED' && shop.block_expired_sale}>
                              {bt.batch_no} · Exp {fmtExpiry(bt.expiry_date)} · {unitsDisplay(bt.qty_units, l.units_per_pack, '')}{bt.expiry_status === 'EXPIRED' ? ' · EXPIRED' : ''}
                            </option>
                          ))}
                        </select>
                        {b && b.expiry_status !== 'OK' && <div><ExpiryBadge status={b.expiry_status} days={b.days_left} /></div>}
                      </td>
                      <td className="qty-cell" data-l="Qty">
                        <input type="number" min="1" value={l.qty} onChange={(e) => update(l.key, { qty: Math.max(1, +e.target.value || 1) })} />
                        {l.units_per_pack > 1 && shop.allow_loose_sale && (
                          <select value={l.unit_type} onChange={(e) => update(l.key, { unit_type: e.target.value })}>
                            <option value="PACK">{l.pack_label || 'Strip'}</option>
                            <option value="UNIT">Loose</option>
                          </select>
                        )}
                        {over && <div className="red-t small">Only {unitsDisplay(avail, l.units_per_pack, l.pack_label)}</div>}
                      </td>
                      <td data-l="Disc %"><input type="number" min="0" max="100" className="w60" value={l.discount_pct}
                        disabled={!can('give_discount') && !can('approve_discount')}
                        onChange={(e) => update(l.key, { discount_pct: e.target.value })} /></td>
                      <td className="r" data-l="Rate">{inr(b ? (b.sale_rate || b.mrp) : 0)}<div className="muted small">per {l.pack_label || 'pack'}</div></td>
                      <td className="r" data-l="Amount"><b>{inr(c.amount)}</b></td>
                      <td><button className="btn ghost" onClick={() => remove(l.key)} title="Remove">🗑</button></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="bill-right">
        <div className="card tight">
          <Field label="Mobile"><input value={cust.customer_phone} onBlur={lookupCustomer} maxLength={10} inputMode="numeric"
            onChange={(e) => setCust({ ...cust, customer_phone: e.target.value.replace(/\D/g, '') })} /></Field>
          <Field label="Customer / Patient name"><input value={cust.customer_name} onChange={(e) => setCust({ ...cust, customer_name: e.target.value })} /></Field>
          {custInfo?.loyalty?.enabled && loyaltyOn && (
            <div className="loyalty-box">
              ⭐ <b>{custInfo.loyalty.points}</b> points (worth {inr(custInfo.loyalty.value)})
              {custInfo.loyalty.points >= custInfo.loyalty.min_redeem ? (
                <div className="inline"><input className="w100" type="number" min="0" max={custInfo.loyalty.points} placeholder="Redeem points"
                  value={redeem} onChange={(e) => setRedeem(e.target.value)} />
                  <button className="btn small" onClick={() => setRedeem(String(Math.floor(custInfo.loyalty.points)))}>Use all</button></div>
              ) : <div className="small muted">Min {custInfo.loyalty.min_redeem} points to redeem</div>}
            </div>
          )}
          {needsRx ? (
            <div className={`rx-box ${(cust.doctor_name && (rx || rxSeen)) ? 'ok' : ''}`} onClick={() => setShowRx(true)}>
              <b>℞ Prescription needed</b> ({[...new Set(rxItems.map(r => r.schedule))].join(', ')})
              <div className="small">{cust.doctor_name ? `Dr. ${cust.doctor_name}` : 'Click to add doctor & prescription (F7)'} {rx ? '· Scan attached ✔' : rxSeen ? '· Seen ✔' : ''}</div>
            </div>
          ) : <button className="btn small ghost" onClick={() => setShowRx(true)}>+ Doctor / prescription (optional)</button>}
        </div>

        <div className="card tight totals">
          <div className="row"><span>Items</span><b>{lines.length}</b></div>
          <div className="row"><span>Total MRP</span><span>{inr(totals.gross)}</span></div>
          <div className="row"><span>Extra discount ₹</span><input className="w100 r" type="number" min="0" value={billDisc}
            disabled={!can('give_discount') && !can('approve_discount')} onChange={(e) => setBillDisc(e.target.value)} /></div>
          {totals.loyalty > 0 && <div className="row green-t"><span>Loyalty points</span><span>- {inr(totals.loyalty)}</span></div>}
          {overLimit && <div className="row orange-t small"><span>Discount {totals.manualPct.toFixed(1)}% is above your limit {myLimit}% – needs approval</span></div>}
          <div className="row net"><span>NET</span><b>{inr(totals.net)}</b></div>
          {totals.saved > 0.5 && <div className="row green-t"><span>Customer saves</span><span>{inr(totals.saved)}</span></div>}
          {canBackdate ? (
            <div className="row"><span>Bill date</span><input type="date" value={billDate} max={todayISO()} onChange={(e) => setBillDate(e.target.value)} /></div>
          ) : <div className="row muted small"><span>Bill date</span><span>🔒 Today</span></div>}
        </div>

        <div className="card tight">
          <div className="paymodes">
            {['CASH', 'UPI', 'CARD', 'CREDIT'].map((m, i) => (
              <button key={m} className={`btn ${mode === m ? 'primary' : ''}`} onClick={() => setMode(m)}>
                {{ CASH: '💵 Cash', UPI: '📱 UPI', CARD: '💳 Card', CREDIT: '📒 Udhaar' }[m]}<small className="hide-mobile"> Alt+{i + 1}</small>
              </button>
            ))}
          </div>
          {mode === 'CASH' && <Field label="Cash received"><input type="number" inputMode="decimal" value={received} onChange={(e) => setReceived(e.target.value)} /></Field>}
          {change !== null && <div className={`change ${change < 0 ? 'red-t' : ''}`}>{change >= 0 ? `Return ₹ ${change.toFixed(2)}` : `Short by ₹ ${(-change).toFixed(2)}`}</div>}
          {mode === 'UPI' && shop.upi_id && <div className="small muted">UPI ID: <b>{shop.upi_id}</b></div>}
          {(mode === 'UPI' || mode === 'CARD') && <Field label="Txn / reference no. (optional)"><input value={payRef} onChange={(e) => setPayRef(e.target.value)} /></Field>}
          {mode === 'CREDIT' && <Field label="Paid now (rest is udhaar)" hint="Name & mobile required"><input type="number" value={received} onChange={(e) => setReceived(e.target.value)} /></Field>}
          <div className="save-btns">
            <button className="btn primary big" disabled={saving} onClick={() => save(true)}>🖨 Save & Print <small className="hide-mobile">F10</small></button>
            <button className="btn big" disabled={saving} onClick={() => save(false)}>Save <small className="hide-mobile">F9</small></button>
          </div>
          <button className="btn ghost small" onClick={reset}>Clear bill (F8)</button>
          {lastSale && (
            <div className="last-bill">
              <div className="small">Last bill <b>{lastSale.bill_no}</b> · {inr(lastSale.net_amount)}</div>
              <div className="inline">
                <button className="btn small" onClick={() => printBill(lastSale, shop, { duplicate: true })}>🖨 Reprint</button>
                <button className="btn small wa" disabled={!lastSale.customer_phone} title={lastSale.customer_phone ? '' : 'No mobile number on this bill'}
                  onClick={() => openWhatsApp(lastSale.customer_phone, billWhatsAppText(lastSale, shop))}>WhatsApp bill</button>
                {lastSale.items?.some(i => i.dose || i.dose_note) &&
                  <button className="btn small" onClick={() => printHTML(buildDoseStickersHTML(lastSale, shop, localStorage.getItem('rn_sticker_size') || '50x25'))}>💊 Dose stickers</button>}
              </div>
            </div>
          )}
          <div className="muted small">Billing as {user?.full_name} · discount limit {myLimit}%</div>
        </div>
      </div>

      {showRx && <RxModal cust={cust} setCust={setCust} rx={rx} setRx={setRx} rxSeen={rxSeen} setRxSeen={setRxSeen}
        needsRx={needsRx} strict={strictRx} needsDocAddr={needsDocAddr} onClose={() => { setShowRx(false); focusScan() }} />}
      {notFound && <NotFoundModal info={notFound} onClose={() => { setNotFound(null); focusScan() }} />}
      {doseFor && <DoseModal line={doseFor} canRefill={has('refill_reminders')} onClose={() => setDoseFor(null)}
        onSave={(p) => { update(doseFor.key, p); setDoseFor(null) }} />}
      {approval && <ApprovalModal message={approval.message} onDone={(r) => { approval.resolve(r); setApproval(null) }} />}
      {expiredAsk && (
        <Modal title="Expired medicine" onClose={() => { expiredAsk.resolve(false); setExpiredAsk(null) }}
          footer={<><button className="btn" onClick={() => { expiredAsk.resolve(false); setExpiredAsk(null) }}>Go back to the bill</button>
            <button className="btn danger" onClick={() => { expiredAsk.resolve(true); setExpiredAsk(null) }}>Bill the expired batch</button></>}>
          <div className="alert">{expiredAsk.message}</div>
          <p>Selling expired medicine is not allowed under the Drugs & Cosmetics Act. This will be recorded in the activity log.</p>
        </Modal>
      )}
      {profile && null}
    </div>
  )
}

function DoseModal({ line, onClose, onSave, canRefill }) {
  const [d, setD] = useState({ dose: line.dose || '', dose_note: line.dose_note || '', refill_days: line.refill_days || '' })
  return (
    <Modal title={`Dose – ${line.name}`} onClose={onClose} footer={<button className="btn primary" onClick={() => onSave(d)}>Save</button>}>
      <Field label="Dose (Morning-Noon-Night)">
        <input value={d.dose} onChange={(e) => setD({ ...d, dose: e.target.value })} placeholder="1-0-1" />
      </Field>
      <div className="chips">{DOSE_PRESETS.map(p => <button key={p} className={`chip ${d.dose === p ? 'on' : ''}`} onClick={() => setD({ ...d, dose: p })}>{p}</button>)}</div>
      <Field label="Instructions"><input value={d.dose_note} onChange={(e) => setD({ ...d, dose_note: e.target.value })} placeholder="After food, 5 days" /></Field>
      <div className="chips">{DOSE_NOTES.map(p => <button key={p} className="chip" onClick={() => setD({ ...d, dose_note: d.dose_note ? `${d.dose_note}, ${p}` : p })}>{p}</button>)}</div>
      {canRefill && <Field label="This quantity lasts (days) – for refill reminder" hint="For regular medicines like BP / sugar / thyroid">
        <input type="number" min="1" value={d.refill_days} onChange={(e) => setD({ ...d, refill_days: e.target.value })} placeholder="30" />
      </Field>}
    </Modal>
  )
}

function ApprovalModal({ message, onDone }) {
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  return (
    <Modal title="Discount approval" onClose={() => onDone(null)}
      footer={<><button className="btn" onClick={() => onDone(null)}>Cancel</button>
        <button className="btn primary" disabled={!u || !p} onClick={() => onDone({ username: u, secret: p })}>Approve</button></>}>
      <p>{message}</p>
      <Field label="Owner / manager username"><input autoFocus value={u} onChange={(e) => setU(e.target.value.toLowerCase())} /></Field>
      <Field label="Approval PIN or password"><input type="password" value={p} onChange={(e) => setP(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && u && p) onDone({ username: u, secret: p }) }} /></Field>
    </Modal>
  )
}

function RxModal({ cust, setCust, rx, setRx, rxSeen, setRxSeen, needsRx, strict, needsDocAddr, onClose }) {
  const toast = useToast()
  const [uploading, setUploading] = useState(false)
  const [doctors, setDoctors] = useState([])
  const set = (k) => (e) => setCust({ ...cust, [k]: e.target.value })
  useEffect(() => { api.get('/api/doctors').then(setDoctors).catch(() => {}) }, [])

  const upload = async (file) => {
    if (!file) return
    setUploading(true)
    const fd = new FormData()
    fd.append('file', file)
    ;['customer_name:patient_name', 'customer_phone:patient_phone', 'doctor_name:doctor_name', 'doctor_reg_no:doctor_reg_no', 'doctor_address:doctor_address']
      .forEach(p => { const [a, b] = p.split(':'); if (cust[a]) fd.append(b, cust[a]) })
    try { setRx(await api.post('/api/prescriptions', fd)); toast.ok('Prescription saved') } catch (e) { toast.error(e.message) }
    setUploading(false)
  }
  const pickDoctor = (name) => {
    const d = doctors.find(x => x.name === name)
    setCust({ ...cust, doctor_name: name, ...(d ? { doctor_reg_no: d.reg_no || '', doctor_address: d.address || '' } : {}) })
  }

  return (
    <Modal title="Doctor & Prescription" onClose={onClose} footer={<button className="btn primary" onClick={onClose}>Done</button>}>
      {needsRx && <div className="info">
        This bill has prescription (Rx) medicines. As per Drugs & Cosmetics Rules, sell Schedule H / H1 / X only against a Registered Medical Practitioner's prescription.
        {needsDocAddr && ' Schedule H1/X entries go into the register automatically – doctor address or registration no. is needed.'}
        {strict && ' Schedule X: prescription copy must be kept (scan is mandatory).'}
      </div>}
      <div className="grid2">
        <Field label="Patient name" required={needsRx}><input value={cust.customer_name} onChange={set('customer_name')} /></Field>
        <Field label="Patient address"><input value={cust.customer_address} onChange={set('customer_address')} /></Field>
        <Field label="Doctor name" required={needsRx}>
          <input list="doclist" value={cust.doctor_name} onChange={(e) => pickDoctor(e.target.value)} />
          <datalist id="doclist">{doctors.map(d => <option key={d.id} value={d.name} />)}</datalist>
        </Field>
        <Field label="Doctor Reg. No."><input value={cust.doctor_reg_no} onChange={set('doctor_reg_no')} /></Field>
        <Field label="Doctor address / clinic" required={needsDocAddr}><input value={cust.doctor_address} onChange={set('doctor_address')} /></Field>
        <Field label="Customer GSTIN (B2B, optional)"><input value={cust.customer_gstin} onChange={set('customer_gstin')} /></Field>
      </div>
      <div className="rx-upload">
        <label className="btn">
          📷 {rx ? 'Replace prescription scan' : 'Scan / upload prescription'}
          <input type="file" accept="image/*,application/pdf" capture="environment" hidden onChange={(e) => upload(e.target.files[0])} />
        </label>
        {uploading && <span>Uploading…</span>}
        {rx && <span className="green-t">✔ {rx.file_name} attached</span>}
        {rx && <button className="btn ghost small" onClick={() => setRx(null)}>Remove</button>}
      </div>
      {needsRx && !strict && (
        <label className="check big"><input type="checkbox" checked={rxSeen} onChange={(e) => setRxSeen(e.target.checked)} /> I have seen the doctor's original prescription</label>
      )}
    </Modal>
  )
}

function NotFoundModal({ info, onClose }) {
  const { can } = useAuth()
  return (
    <Modal title="Medicine not found" onClose={onClose} footer={<button className="btn" onClick={onClose}>OK</button>}>
      <p>No medicine found for <b>{info.code}</b>.</p>
      {info.gs1 && <p className="muted">Pack code: Batch {info.gs1.batch || '-'} · Exp {info.gs1.expiry || '-'}</p>}
      {can('stock_in') ? <p>Add it first in <b>Stock In</b> (scan the same barcode there) and then bill it.</p>
        : <p>Ask the stock keeper to add this medicine.</p>}
    </Modal>
  )
}
