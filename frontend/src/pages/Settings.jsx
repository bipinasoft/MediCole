import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { buildBillHTML, printHTML } from '../components/printBill'
import { Badge, Field, useToast } from '../components/ui'
import { fmtDateTime, openWhatsApp } from '../utils'

function LogoPicker({ value, onChange }) {
  const pick = (file) => {
    if (!file) return
    const img = new Image()
    const reader = new FileReader()
    reader.onload = () => {
      img.onload = () => { // shrink to max 400px wide so bills stay light
        const scale = Math.min(1, 400 / img.width, 160 / img.height)
        const c = document.createElement('canvas')
        c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale)
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height)
        onChange(c.toDataURL('image/png'))
      }
      img.src = reader.result
    }
    reader.readAsDataURL(file)
  }
  return (
    <div className="field"><span>Shop logo (printed on bills)</span>
      <div className="inline">{value && <img src={value} alt="" style={{ maxHeight: 50, border: '1px solid #ddd' }} />}
        <label className="btn small">Choose image<input type="file" accept="image/*" hidden onChange={(e) => pick(e.target.files[0])} /></label>
        {value && <button type="button" className="btn small ghost" onClick={() => onChange('')}>Remove</button>}</div></div>
  )
}

export function ShopFields({ f, setF, superAdmin }) {
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const txt = (k, label, props = {}) => <Field label={label} required={props.required}><input value={f[k] ?? ''} onChange={set(k)} {...props} required={undefined} /></Field>
  return <>
    <h4>Shop details (printed on every bill)</h4>
    <div className="grid3">
      {superAdmin && txt('name', 'Shop name', { required: true })}
      {superAdmin && !f.id && txt('code', 'Shop code (optional)', { placeholder: 'auto' })}
      {txt('owner_name', 'Owner name')}
      {txt('address', 'Address')}{txt('city', 'City')}{txt('state', 'State')}{txt('pincode', 'PIN code')}
      {txt('phone', 'Phone')}{txt('email', 'Email')}
      {txt('gstin', 'GSTIN', { placeholder: '27ABCDE1234F1Z5' })}
      {txt('drug_license_20', 'Drug licence – Form 20')}{txt('drug_license_21', 'Drug licence – Form 21')}
      {txt('drug_license_x', 'Schedule X licence (Form 20F), if any')}{txt('fssai_no', 'FSSAI no. (if selling food items)')}
      {txt('pharmacist_name', 'Registered pharmacist name')}{txt('pharmacist_reg_no', 'Pharmacist reg. no.')}
      {txt('invoice_prefix', 'Bill number prefix', { maxLength: 8 })}
      {txt('upi_id', 'UPI ID (printed on bills)', { placeholder: 'shopname@upi' })}
      {txt('public_base_url', 'Public web address (for WhatsApp bill links & online orders)', { placeholder: 'https://billing.myshop.in' })}
      {superAdmin && <Field label="Plan"><select value={f.plan || 'PRO'} onChange={set('plan')}><option value="FREE">Free</option><option value="BASIC">Basic (+ GST reports, import, staff control, accounts)</option><option value="PRO">Pro (everything)</option></select></Field>}
    </div>
    <LogoPicker value={f.logo_data} onChange={(v) => setF({ ...f, logo_data: v })} />
    {txt('bill_footer', 'Bill footer message')}
    <h4>Billing rules</h4>
    <div className="grid3">
      <Field label="Default bill size"><select value={f.print_format || 'thermal'} onChange={set('print_format')}>
        <option value="thermal">Thermal 80mm (POS printer)</option><option value="thermal58">Thermal 58mm</option><option value="a5">A5 sheet</option><option value="a4">A4 sheet</option></select></Field>
      <Field label="'Sell first' alert (days before expiry)"><input type="number" value={f.near_expiry_days ?? 30} onChange={set('near_expiry_days')} /></Field>
      <Field label="'Expiring soon' alert (days before expiry)"><input type="number" value={f.expiry_alert_days ?? 90} onChange={set('expiry_alert_days')} /></Field>
    </div>
    <div className="row-gap">
      <label className="check"><input type="checkbox" checked={f.block_expired_sale !== false} onChange={set('block_expired_sale')} /> Block billing of expired medicine</label>
      <label className="check"><input type="checkbox" checked={f.allow_loose_sale !== false} onChange={set('allow_loose_sale')} /> Allow loose tablet sale (cut strips)</label>
      <label className="check"><input type="checkbox" checked={!!f.rx_upload_required_h} onChange={set('rx_upload_required_h')} /> Prescription scan mandatory for Schedule H</label>
      <label className="check"><input type="checkbox" checked={!!f.rx_upload_required_h1} onChange={set('rx_upload_required_h1')} /> Prescription scan mandatory for Schedule H1</label>
      {superAdmin && <label className="check"><input type="checkbox" checked={f.is_active !== false} onChange={set('is_active')} /> Shop active</label>}
    </div>
    <h4>Staff control</h4>
    <div className="grid3">
      <Field label="Discount staff can give without approval (%)" hint="Per-person limit can be set in Staff"><input type="number" min="0" max="100" value={f.default_max_discount ?? 10} onChange={set('default_max_discount')} /></Field>
      <Field label="Bill lock – cancel allowed within (hours)" hint="0 = only today's bills. After this only Return is allowed"><input type="number" min="0" value={f.bill_lock_hours ?? 24} onChange={set('bill_lock_hours')} /></Field>
      <Field label="Bill date can be changed up to (days back)" hint="Only for staff with 'Change bill date'. 0 = bill date locked"><input type="number" min="0" value={f.backdate_days ?? 0} onChange={set('backdate_days')} /></Field>
    </div>
    <h4>Loyalty points</h4>
    <div className="grid4">
      <label className="check"><input type="checkbox" checked={!!f.loyalty_enabled} onChange={set('loyalty_enabled')} /> Loyalty points on</label>
      <Field label="Points per ₹100"><input type="number" min="0" step="0.5" value={f.loyalty_points_per_100 ?? 1} onChange={set('loyalty_points_per_100')} /></Field>
      <Field label="₹ value of 1 point"><input type="number" min="0" step="0.25" value={f.loyalty_point_value ?? 1} onChange={set('loyalty_point_value')} /></Field>
      <Field label="Min points to redeem"><input type="number" min="0" value={f.loyalty_min_redeem ?? 50} onChange={set('loyalty_min_redeem')} /></Field>
    </div>
    <h4>Online orders & WhatsApp</h4>
    <div className="grid3">
      <label className="check"><input type="checkbox" checked={!!f.online_orders_enabled} onChange={set('online_orders_enabled')} /> Take online orders (public order page)</label>
      {txt('wa_owner_phone', "Owner's WhatsApp number (daily reports)", { placeholder: '98xxxxxxxx' })}
      <label className="check"><input type="checkbox" checked={!!f.wa_bill_to_customer} onChange={set('wa_bill_to_customer')} /> Send bill to customer automatically (needs WhatsApp API)</label>
    </div>
    <div className="row-gap">
      <label className="check"><input type="checkbox" checked={f.wa_daily_collection !== false} onChange={set('wa_daily_collection')} /> Day's collection every night (9:30 pm)</label>
      <label className="check"><input type="checkbox" checked={f.wa_daily_shortage !== false} onChange={set('wa_daily_shortage')} /> Shortage list every morning</label>
      <label className="check"><input type="checkbox" checked={f.wa_monthly_expiry !== false} onChange={set('wa_monthly_expiry')} /> Expiry list on 1st of month</label>
      <label className="check"><input type="checkbox" checked={f.wa_weekly_near_expiry !== false} onChange={set('wa_weekly_near_expiry')} /> Near-expiry list with party name every Monday</label>
    </div>
  </>
}

export default function Settings() {
  const { shop, can, refresh, mode } = useAuth()
  const toast = useToast()
  const [f, setF] = useState({ ...shop })
  const [local, setLocal] = useState({
    pos: localStorage.getItem('rn_pos_mode') === '1', silent: localStorage.getItem('rn_silent_print') === '1',
    format: localStorage.getItem('rn_print_format') || '', loose: localStorage.getItem('rn_default_loose') === '1',
    wa: localStorage.getItem('rn_auto_whatsapp') === '1', sticker: localStorage.getItem('rn_sticker_size') || '50x25',
  })
  const [pw, setPw] = useState({ old_password: '', new_password: '' })

  const saveLocal = (patch) => {
    const n = { ...local, ...patch }
    setLocal(n)
    localStorage.setItem('rn_pos_mode', n.pos ? '1' : '0')
    localStorage.setItem('rn_silent_print', n.silent ? '1' : '0')
    localStorage.setItem('rn_default_loose', n.loose ? '1' : '0')
    localStorage.setItem('rn_auto_whatsapp', n.wa ? '1' : '0')
    localStorage.setItem('rn_sticker_size', n.sticker)
    n.format ? localStorage.setItem('rn_print_format', n.format) : localStorage.removeItem('rn_print_format')
  }
  const saveShop = async () => {
    try {
      const body = { ...f }
      ;['id', 'name', 'code', 'created_at', 'updated_at', 'server_updated_at', 'is_deleted', 'sync_pending', 'is_active', 'device_count', 'subscription_till', 'plan']
        .forEach(k => delete body[k])
      Object.keys(body).forEach(k => { if (body[k] === '') body[k] = null })
      await api.put('/api/shops/current', body); await refresh(); toast.ok('Shop settings saved')
    } catch (e) { toast.error(e.message) }
  }
  const testPrint = () => {
    const sample = { bill_no: 'TEST-0001', bill_date: new Date().toISOString().replace('Z', ''), customer_name: 'Test Patient', payment_mode: 'CASH',
      items: [{ medicine_name: 'Sample Tablet 500', batch_no: 'B123', expiry_date: '2027-11-30', qty_units: 10, units_per_pack: 10, mrp: 50, amount: 50, gst_rate: 12, taxable_amount: 44.64, tax_amount: 5.36, schedule: 'OTC', hsn_code: '3004' }],
      gross_amount: 50, item_discount: 0, bill_discount: 0, taxable_amount: 44.64, cgst: 2.68, sgst: 2.68, round_off: 0, net_amount: 50, paid_amount: 50, user_name: 'Test' }
    printHTML(buildBillHTML(sample, shop, local.format || shop.print_format), { silent: false })
  }
  const changePw = async () => {
    try { await api.post('/api/auth/change-password', pw); toast.ok('Password changed'); setPw({ old_password: '', new_password: '' }) } catch (e) { toast.error(e.message) }
  }

  return (
    <div>
      <div className="card">
        <h2>🖥 This counter (saved on this computer only)</h2>
        <div className="row-gap">
          <label className="check big"><input type="checkbox" checked={local.pos} onChange={(e) => saveLocal({ pos: e.target.checked })} /> POS mode – full-screen fast billing screen</label>
          <label className="check"><input type="checkbox" checked={local.silent} onChange={(e) => saveLocal({ silent: e.target.checked })} /> Print directly to default printer without asking (desktop app)</label>
          <label className="check"><input type="checkbox" checked={local.loose} onChange={(e) => saveLocal({ loose: e.target.checked })} /> Scanned items default to loose units</label>
          <label className="check"><input type="checkbox" checked={local.wa} onChange={(e) => saveLocal({ wa: e.target.checked })} /> Open WhatsApp with the bill after saving (when mobile is entered)</label>
        </div>
        <div className="inline">
          <Field label="Bill size on this counter"><select value={local.format} onChange={(e) => saveLocal({ format: e.target.value })}>
            <option value="">Use shop default</option><option value="thermal">Thermal 80mm</option><option value="thermal58">Thermal 58mm</option><option value="a5">A5</option><option value="a4">A4</option></select></Field>
          <Field label="Dose sticker size (mm)"><select value={local.sticker} onChange={(e) => saveLocal({ sticker: e.target.value })}>
            {['50x25', '38x25', '50x30', '65x38'].map(x => <option key={x}>{x}</option>)}</select></Field>
          <button className="btn" onClick={testPrint}>🖨 Test print</button>
        </div>
        <p className="muted">Barcode scanner: any USB / Bluetooth scanner in "keyboard" mode works – just scan in the search box. 2D scanners also read GS1 QR / DataMatrix codes (batch & expiry fill automatically).</p>
      </div>

      {can('settings') && (
        <div className="card">
          <h2>🏪 Shop profile & rules</h2>
          {mode === 'desktop' && <p className="info">On a linked desktop, change these in the web version; they arrive here on the next sync.</p>}
          <ShopFields f={f} setF={setF} />
          <button className="btn primary big" onClick={saveShop}>Save shop settings</button>
        </div>
      )}

      {can('settings') && <WhatsAppCard />}

      <div className="card">
        <h2>🔒 Change my password</h2>
        <div className="grid3">
          <Field label="Old password"><input type="password" value={pw.old_password} onChange={(e) => setPw({ ...pw, old_password: e.target.value })} /></Field>
          <Field label="New password"><input type="password" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
          <div className="field"><span>&nbsp;</span><button className="btn" onClick={changePw}>Change password</button></div>
        </div>
      </div>
    </div>
  )
}


function WhatsAppCard() {
  const toast = useToast()
  const { shop, has } = useAuth()
  const [st, setSt] = useState(null)
  const [logs, setLogs] = useState([])
  const load = () => { api.get('/api/notify/status').then(setSt).catch(() => {}); api.get('/api/notify/logs').then(setLogs).catch(() => {}) }
  useEffect(() => { load() }, [])
  const share = async (kind) => {
    try { const r = await api.get(`/api/notify/share/${kind}`); openWhatsApp(r.owner_phone || '', r.text) } catch (e) { toast.error(e.message) }
  }
  const send = async (kind) => {
    try { const r = await api.post(`/api/notify/send/${kind}`, {}); r.ok ? toast.ok(r.message) : toast.warn(r.message); load() } catch (e) { toast.error(e.message) }
  }
  const KINDS = [['DAILY_COLLECTION', "Today's collection"], ['DAILY_SHORTAGE', 'Shortage list'], ['MONTHLY_EXPIRY', 'Expiry list'], ['NEAR_EXPIRY', 'Near-expiry with party']]
  return (
    <div className="card">
      <h2>💬 WhatsApp reports</h2>
      {st && (st.configured
        ? <p className="info">Automatic WhatsApp is connected ({st.provider}). Reports go to {shop.wa_owner_phone || '— set owner number above —'} on schedule.</p>
        : <p className="info">Automatic sending needs a WhatsApp Business API account (set by your administrator in the server settings). Until then, use the buttons below – WhatsApp opens with the message ready, you just press send.</p>)}
      <table className="tbl compact"><tbody>{KINDS.map(([k, label]) => (
        <tr key={k}><td>{label}</td><td className="nowrap">
          <button className="btn small wa" onClick={() => share(k)}>Share on WhatsApp</button>
          {st?.configured && has('whatsapp_auto') && <button className="btn small" onClick={() => send(k)}>Send now (API)</button>}
        </td></tr>))}</tbody></table>
      {logs.length > 0 && <>
        <h4>Recent messages</h4>
        <table className="tbl compact"><tbody>{logs.slice(0, 15).map(l => <tr key={l.id}><td>{fmtDateTime(l.created_at)}</td><td>{l.kind}</td><td>{l.recipient}</td>
          <td><Badge color={l.status === 'SENT' ? 'green' : l.status === 'FAILED' ? 'red' : 'gray'}>{l.status}</Badge></td><td className="small">{l.detail}</td></tr>)}</tbody></table>
      </>}
    </div>
  )
}
