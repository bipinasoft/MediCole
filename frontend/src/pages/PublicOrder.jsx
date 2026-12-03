import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'

/** Public page for customers: /#/shop/<CODE>  (no login). */
export default function PublicOrder() {
  const { code } = useParams()
  const [shop, setShop] = useState(null)
  const [err, setErr] = useState('')
  const [f, setF] = useState({ customer_name: '', customer_phone: '', items_text: '', address: '', delivery_type: 'PICKUP' })
  const [file, setFile] = useState(null)
  const [done, setDone] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { fetch(`/api/public/shop/${code}`).then(r => r.ok ? r.json() : Promise.reject()).then(setShop).catch(() => setErr('Shop not found')) }, [code])

  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr('')
    const fd = new FormData()
    Object.entries(f).forEach(([k, v]) => fd.append(k, v))
    if (file) fd.append('file', file)
    try {
      const r = await fetch(`/api/public/shop/${code}/orders`, { method: 'POST', body: fd })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail || 'Could not place order')
      setDone(d)
    } catch (e2) { setErr(e2.message) }
    setBusy(false)
  }
  if (err && !shop) return <div className="public"><div className="login-card"><h2>{err}</h2></div></div>
  if (!shop) return <div className="public"><p>Loading…</p></div>
  return (
    <div className="public">
      <form className="login-card" onSubmit={submit}>
        <div className="center">{shop.logo_data && <img src={shop.logo_data} alt="" style={{ maxHeight: 60 }} />}
          <h2>{shop.name}</h2><p className="muted">{[shop.address, shop.city].filter(Boolean).join(', ')}{shop.phone ? ` · ${shop.phone}` : ''}</p></div>
        {done ? <div className="info"><h3>✔ {done.message}</h3></div> : !shop.orders_enabled ? <div className="alert">This shop is not taking online orders right now. Please call {shop.phone}.</div> : <>
          <h3>Order medicines</h3>
          <label className="field"><span>Your name *</span><input required value={f.customer_name} onChange={(e) => setF({ ...f, customer_name: e.target.value })} /></label>
          <label className="field"><span>Mobile (WhatsApp) *</span><input required inputMode="numeric" maxLength={10} value={f.customer_phone} onChange={(e) => setF({ ...f, customer_phone: e.target.value.replace(/\D/g, '') })} /></label>
          <label className="field"><span>Medicines you need</span><textarea rows={4} value={f.items_text} placeholder={'Dolo 650 - 2 strips\nThyronorm 50 - 1 bottle'} onChange={(e) => setF({ ...f, items_text: e.target.value })} /></label>
          <label className="field"><span>Prescription photo (needed for Rx medicines)</span><input type="file" accept="image/*,application/pdf" capture="environment" onChange={(e) => setFile(e.target.files[0])} /></label>
          <div className="tabs"><button type="button" className={f.delivery_type === 'PICKUP' ? 'on' : ''} onClick={() => setF({ ...f, delivery_type: 'PICKUP' })}>🏪 I will pick up</button>
            <button type="button" className={f.delivery_type === 'DELIVERY' ? 'on' : ''} onClick={() => setF({ ...f, delivery_type: 'DELIVERY' })}>🛵 Home delivery</button></div>
          {f.delivery_type === 'DELIVERY' && <label className="field"><span>Delivery address</span><textarea rows={2} value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} /></label>}
          {err && <div className="alert">{err}</div>}
          <button className="btn primary big" disabled={busy}>{busy ? 'Sending…' : 'Place order'}</button>
          <p className="small muted">Prescription medicines are given only against a valid doctor's prescription. The shop will confirm price and availability.</p>
        </>}
      </form>
    </div>
  )
}
