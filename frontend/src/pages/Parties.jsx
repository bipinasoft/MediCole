import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Field, Modal, useToast } from '../components/ui'
import { fmtDate, inr, openWhatsApp } from '../utils'

const TYPES = {
  customers: { label: 'Customers', fields: [['name', 'Name'], ['phone', 'Mobile'], ['address', 'Address'], ['age', 'Age'], ['gender', 'Gender'], ['notes', 'Notes']] },
  doctors: { label: 'Doctors', fields: [['name', 'Name'], ['reg_no', 'Registration no.'], ['qualification', 'Qualification'], ['address', 'Clinic address'], ['phone', 'Phone']] },
  suppliers: { label: 'Suppliers', perm: 'suppliers', fields: [['name', 'Name'], ['contact_person', 'Contact person'], ['phone', 'Phone'], ['gstin', 'GSTIN'], ['drug_license', 'Drug licence'], ['address', 'Address'], ['email', 'Email']] },
}

export default function Parties() {
  const { can, has, shop } = useAuth()
  const [tab, setTab] = useState('customers')
  const [rows, setRows] = useState([])
  const [q, setQ] = useState('')
  const [edit, setEdit] = useState(null)
  const [dues, setDues] = useState([])
  const toast = useToast()
  const T = TYPES[tab]

  const [refills, setRefills] = useState([])
  const [loyal, setLoyal] = useState([])
  const load = () => {
    if (tab === 'dues') return api.get('/api/credit/outstanding').then(setDues)
    if (tab === 'refills') return api.get('/api/refills?days_ahead=7').then(setRefills).catch(e => toast.error(e.message))
    if (tab === 'loyalty') return api.get('/api/loyalty/top').then(setLoyal).catch(e => toast.error(e.message))
    api.get(`/api/${tab}?q=${encodeURIComponent(q)}`).then(setRows).catch(() => setRows([]))
  }
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t) }, [tab, q]) // eslint-disable-line

  const save = async () => {
    try {
      edit.id ? await api.put(`/api/${tab}/${edit.id}`, edit) : await api.post(`/api/${tab}`, edit)
      toast.ok('Saved'); setEdit(null); load()
    } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="card">
      <div className="head-row">
        <div className="tabs">
          {Object.entries(TYPES).filter(([, t]) => !t.perm || can(t.perm)).map(([k, t]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{t.label}</button>)}
          <button className={tab === 'dues' ? 'on' : ''} onClick={() => setTab('dues')}>Credit dues (udhaar)</button>
          {has('refill_reminders') && <button className={tab === 'refills' ? 'on' : ''} onClick={() => setTab('refills')}>Refill reminders</button>}
          {has('loyalty') && shop?.loyalty_enabled && <button className={tab === 'loyalty' ? 'on' : ''} onClick={() => setTab('loyalty')}>Loyalty points</button>}
        </div>
        {TYPES[tab] && <button className="btn primary" onClick={() => setEdit({})}>+ Add</button>}
      </div>
      {tab === 'refills' ? (<>
        <p className="muted">Customers whose regular medicine will finish in the next 7 days (from "lasts N days" entered at billing). Send a reminder on WhatsApp.</p>
        <table className="tbl"><thead><tr><th>Customer</th><th>Medicine</th><th>Last bought</th><th>Due</th><th></th></tr></thead>
          <tbody>{refills.map((r, i) => <tr key={i} className={r.days_left < 0 ? 'row-orange' : ''}>
            <td>{r.customer_name}<div className="small">{r.customer_phone}</div></td><td>{r.medicine_name}</td><td>{fmtDate(r.last_date)} ({r.refill_days} days)</td>
            <td>{r.days_left < 0 ? <b className="red-t">{-r.days_left} day{r.days_left === -1 ? '' : 's'} overdue</b> : r.days_left === 0 ? <b>Today</b> : `in ${r.days_left} day${r.days_left === 1 ? '' : 's'}`}</td>
            <td><button className="btn small wa" onClick={() => openWhatsApp(r.customer_phone, `Namaste ${r.customer_name || ''}, your medicine ${r.medicine_name} from ${shop.name} may be finishing ${r.days_left <= 0 ? 'now' : 'in ' + r.days_left + ' days'}. Reply to this message and we will keep it ready for you.${shop.phone ? ' Call: ' + shop.phone : ''}`)}>Remind</button></td></tr>)}</tbody>
        </table>{refills.length === 0 && <p className="muted">No refills due.</p>}
      </>) : tab === 'loyalty' ? (
        <table className="tbl"><thead><tr><th>Customer</th><th>Mobile</th><th className="r">Points</th><th className="r">Worth</th></tr></thead>
          <tbody>{loyal.map(c => <tr key={c.id}><td>{c.name}</td><td>{c.phone}</td><td className="r"><b>{c.loyalty_points}</b></td><td className="r">{inr(c.loyalty_points * (shop.loyalty_point_value || 1))}</td></tr>)}</tbody>
        </table>
      ) : tab === 'dues' ? (
        <table className="tbl"><thead><tr><th>Customer</th><th>Mobile</th><th className="r">Bills</th><th className="r">Due</th><th></th></tr></thead>
          <tbody>{dues.map((d, i) => <tr key={i}><td>{d.customer_name}</td><td>{d.customer_phone}</td><td className="r">{d.bills}</td><td className="r red-t"><b>{inr(d.due)}</b></td>
            <td><button className="btn small wa" onClick={() => openWhatsApp(d.customer_phone, `Namaste ${d.customer_name || ''}, a gentle reminder from ${shop.name}: ${inr(d.due)} is pending on your account.${shop.upi_id ? ' Pay by UPI: ' + shop.upi_id : ''} Thank you.`)}>Remind</button></td></tr>)}</tbody>
        </table>
      ) : <>
        <div className="filters"><input placeholder="Search name or phone" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <table className="tbl">
          <thead><tr>{T.fields.slice(0, 4).map(([k, l]) => <th key={k}>{l}</th>)}<th></th></tr></thead>
          <tbody>{rows.map(r => <tr key={r.id}>{T.fields.slice(0, 4).map(([k]) => <td key={k}>{r[k]}{k === 'name' && tab === 'customers' && r.loyalty_points > 0 ? <span className="small muted"> ⭐{r.loyalty_points}</span> : null}</td>)}
            <td><button className="btn small ghost" onClick={() => setEdit(r)}>Edit</button></td></tr>)}</tbody>
        </table>
      </>}
      {edit && <Modal title={`${edit.id ? 'Edit' : 'Add'} ${T.label.slice(0, -1)}`} onClose={() => setEdit(null)} footer={<button className="btn primary" onClick={save}>Save</button>}>
        {T.fields.map(([k, l]) => <Field key={k} label={l} required={k === 'name'}><input value={edit[k] || ''} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></Field>)}
      </Modal>}
    </div>
  )
}
