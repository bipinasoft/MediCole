import { useEffect, useState } from 'react'
import { api, qs } from '../api'
import { useAuth } from '../auth'
import { Field, Loading, Modal, useToast } from '../components/ui'
import { downloadCSV, fmtDate, inr, todayISO } from '../utils'

export default function Accounts() {
  const { has } = useAuth()
  const toast = useToast()
  const [tab, setTab] = useState('daybook')
  const [meta, setMeta] = useState(null)
  const [day, setDay] = useState(todayISO())
  const [book, setBook] = useState(null)
  const [from, setFrom] = useState(todayISO().slice(0, 8) + '01')
  const [to, setTo] = useState(todayISO())
  const [vtype, setVtype] = useState('')
  const [list, setList] = useState(null)
  const [edit, setEdit] = useState(null)
  const [suppliers, setSuppliers] = useState([])

  useEffect(() => { api.get('/api/accounts/meta').then(setMeta); api.get('/api/suppliers').then(setSuppliers).catch(() => {}) }, [])
  const loadBook = () => api.get('/api/accounts/day-book' + qs({ day })).then(setBook).catch(e => toast.error(e.message))
  const loadList = () => api.get('/api/accounts/vouchers' + qs({ date_from: from, date_to: to, voucher_type: vtype })).then(setList).catch(e => toast.error(e.message))
  useEffect(() => { if (tab === 'daybook') loadBook() }, [tab, day]) // eslint-disable-line
  useEffect(() => { if (tab === 'vouchers') loadList() }, [tab, from, to, vtype]) // eslint-disable-line

  if (!has('accounts')) return <div className="card"><h2>Accounts</h2><p>Expense tracking & vouchers are in the Basic plan and above.</p></div>

  const save = async () => {
    try {
      await api.post('/api/accounts/vouchers', { ...edit, amount: +edit.amount, gst_amount: +edit.gst_amount || 0 })
      toast.ok('Saved'); setEdit(null); tab === 'daybook' ? loadBook() : loadList()
    } catch (e) { toast.error(e.message) }
  }
  const del = async (v) => {
    if (!window.confirm(`Delete voucher ${v.voucher_no}?`)) return
    try { await api.del(`/api/accounts/vouchers/${v.id}`); loadList(); loadBook() } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="card">
      <div className="head-row">
        <div className="tabs">
          <button className={tab === 'daybook' ? 'on' : ''} onClick={() => setTab('daybook')}>Day book (cash)</button>
          <button className={tab === 'vouchers' ? 'on' : ''} onClick={() => setTab('vouchers')}>Expenses & vouchers</button>
        </div>
        <div className="inline">
          <button className="btn primary" onClick={() => setEdit({ voucher_type: 'EXPENSE', category: 'Rent', mode: 'CASH', voucher_date: todayISO(), amount: '' })}>+ Expense</button>
          <button className="btn" onClick={() => setEdit({ voucher_type: 'PAYMENT', category: 'Supplier payment', mode: 'BANK', voucher_date: todayISO(), amount: '' })}>+ Pay supplier</button>
          <button className="btn" onClick={() => setEdit({ voucher_type: 'CASH_OUT', category: 'Bank deposit', mode: 'CASH', voucher_date: todayISO(), amount: '' })}>+ Cash in/out</button>
        </div>
      </div>

      {tab === 'daybook' && (!book ? <Loading /> : <>
        <div className="inline"><Field label="Date"><input type="date" value={day} max={todayISO()} onChange={(e) => setDay(e.target.value)} /></Field></div>
        <div className="stats">
          {Object.entries(book.sales_by_mode).map(([m, v]) => <div key={m} className="stat"><small>{m} sale</small><b>{inr(v.amount)}</b><span>{v.bills} bills</span></div>)}
          <div className="stat orange"><small>Udhaar given</small><b>{inr(book.credit_given)}</b></div>
          <div className="stat green"><small>Udhaar collected</small><b>{inr(book.credit_collected)}</b></div>
          <div className="stat red"><small>Expenses</small><b>{inr(book.expenses)}</b></div>
          <div className="stat"><small>Paid to suppliers</small><b>{inr(book.supplier_payments)}</b></div>
          <div className="stat"><small>Refunds</small><b>{inr(book.refunds)}</b></div>
        </div>
        <h3>Money in hand by mode</h3>
        <table className="tbl compact"><thead><tr><th>Mode</th><th className="r">In</th><th className="r">Out</th><th className="r">Net</th></tr></thead>
          <tbody>{Object.entries(book.by_mode).map(([m, v]) => <tr key={m}><td><b>{m}</b></td><td className="r">{inr(v.in)}</td><td className="r">{inr(v.out)}</td><td className="r"><b>{inr(v.net)}</b></td></tr>)}</tbody></table>
        <h3>Vouchers today</h3>
        <VoucherTable rows={book.vouchers} meta={meta} />
      </>)}

      {tab === 'vouchers' && <>
        <div className="filters">
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /><input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          <select value={vtype} onChange={(e) => setVtype(e.target.value)}><option value="">All types</option>{meta && Object.entries(meta.types).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <button className="btn" onClick={() => downloadCSV('vouchers.csv', list?.rows || [])}>⬇ CSV</button>
        </div>
        {!list ? <Loading /> : <>
          <div className="stats">{Object.entries(list.expense_by_category).map(([k, v]) => <div key={k} className="stat"><small>{k}</small><b>{inr(v)}</b></div>)}</div>
          <VoucherTable rows={list.rows} meta={meta} onDelete={del} />
        </>}
      </>}

      {edit && meta && (
        <Modal title={meta.types[edit.voucher_type]} onClose={() => setEdit(null)} footer={<button className="btn primary" onClick={save}>Save</button>}>
          <div className="grid2">
            <Field label="Type"><select value={edit.voucher_type} onChange={(e) => setEdit({ ...edit, voucher_type: e.target.value })}>
              {Object.entries(meta.types).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
            <Field label="Date"><input type="date" value={edit.voucher_date} onChange={(e) => setEdit({ ...edit, voucher_date: e.target.value })} /></Field>
            {edit.voucher_type === 'EXPENSE' ? <Field label="Category"><select value={edit.category} onChange={(e) => setEdit({ ...edit, category: e.target.value })}>
              {meta.expense_categories.map(c => <option key={c}>{c}</option>)}</select></Field>
              : <Field label="Category / purpose"><input value={edit.category || ''} onChange={(e) => setEdit({ ...edit, category: e.target.value })} /></Field>}
            {edit.voucher_type === 'PAYMENT' ? <Field label="Supplier"><select value={edit.supplier_id || ''} onChange={(e) => { const s = suppliers.find(x => x.id === e.target.value); setEdit({ ...edit, supplier_id: s?.id, party_name: s?.name }) }}>
              <option value="">-- select --</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
              : <Field label="Paid to / received from"><input value={edit.party_name || ''} onChange={(e) => setEdit({ ...edit, party_name: e.target.value })} /></Field>}
            <Field label="Amount ₹" required><input type="number" autoFocus value={edit.amount} onChange={(e) => setEdit({ ...edit, amount: e.target.value })} /></Field>
            <Field label="Mode"><select value={edit.mode} onChange={(e) => setEdit({ ...edit, mode: e.target.value })}>{meta.modes.map(m => <option key={m}>{m}</option>)}</select></Field>
            {edit.voucher_type === 'EXPENSE' && <Field label="GST in this bill ₹ (if any)"><input type="number" value={edit.gst_amount || ''} onChange={(e) => setEdit({ ...edit, gst_amount: e.target.value })} /></Field>}
            <Field label="Reference (bill / cheque no.)"><input value={edit.reference || ''} onChange={(e) => setEdit({ ...edit, reference: e.target.value })} /></Field>
          </div>
          <Field label="Note"><input value={edit.notes || ''} onChange={(e) => setEdit({ ...edit, notes: e.target.value })} /></Field>
        </Modal>
      )}
    </div>
  )
}

function VoucherTable({ rows, meta, onDelete }) {
  if (!rows?.length) return <p className="muted">No vouchers.</p>
  return (
    <table className="tbl compact"><thead><tr><th>Date</th><th>No.</th><th>Type</th><th>Category</th><th>Party</th><th>Mode</th><th className="r">Amount</th>{onDelete && <th></th>}</tr></thead>
      <tbody>{rows.map(v => <tr key={v.id}><td>{fmtDate(v.voucher_date)}</td><td>{v.voucher_no}</td><td>{meta?.types[v.voucher_type] || v.voucher_type}</td>
        <td>{v.category}</td><td>{v.party_name}</td><td>{v.mode}</td><td className="r">{inr(v.amount)}</td>
        {onDelete && <td><button className="btn small ghost" onClick={() => onDelete(v)}>🗑</button></td>}</tr>)}</tbody></table>
  )
}
