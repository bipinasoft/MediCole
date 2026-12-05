import { useEffect, useState } from 'react'
import { api, qs } from '../api'
import { useAuth } from '../auth'
import { printHTML } from '../components/printBill'
import { Loading } from '../components/ui'
import { daysAgoISO, downloadCSV, fmtDate, fmtDateTime, inr, todayISO } from '../utils'

const REPORTS = [
  { key: 'sales', label: 'Sales (day-wise)', url: '/api/reports/sales' },
  { key: 'gst', label: 'GST summary', url: '/api/reports/gst' },
  { key: 'h1', label: 'Schedule H1 register', url: '/api/reports/h1-register' },
  { key: 'x', label: 'Schedule X / NDPS register', url: '/api/reports/x-register' },
  { key: 'rx', label: 'All Rx sales', url: '/api/reports/rx-sales' },
  { key: 'top', label: 'Top selling', url: '/api/reports/top-selling' },
  { key: 'profit', label: 'Profit', url: '/api/reports/profit', perm: 'view_profit' },
  { key: 'valuation', label: 'Stock valuation', url: '/api/reports/stock-valuation', noDates: true },
  { key: 'audit', label: 'Activity report (who did what)', url: '/api/reports/audit', perm: 'users' },
]

const REG_COLS = [
  { key: 'sr_no', label: 'Sr' }, { key: 'date', label: 'Date' }, { key: 'bill_no', label: 'Bill no.' },
  { key: 'patient_name', label: 'Patient name' }, { key: 'patient_address', label: 'Patient address' },
  { key: 'doctor_name', label: 'Prescriber name' }, { key: 'doctor_address', label: 'Prescriber address' },
  { key: 'doctor_reg_no', label: 'Reg. no.' }, { key: 'medicine_name', label: 'Drug name' }, { key: 'batch_no', label: 'Batch' },
  { key: 'qty', label: 'Qty supplied' }, { key: 'pharmacist', label: 'Pharmacist' },
]

function Table({ rows, cols }) {
  if (!rows?.length) return <p className="muted">No data for this period.</p>
  return (
    <table className="tbl compact">
      <thead><tr>{cols.map(c => <th key={c.key} className={c.money ? 'r' : ''}>{c.label}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>{cols.map(c => <td key={c.key} className={c.money ? 'r' : ''}>{c.money ? inr(r[c.key]) : c.dt ? fmtDateTime(r[c.key]) : r[c.key]}</td>)}</tr>)}</tbody>
    </table>
  )
}

export default function Reports() {
  const { shop, can } = useAuth()
  const [rep, setRep] = useState('sales')
  const [from, setFrom] = useState(daysAgoISO(6))
  const [to, setTo] = useState(todayISO())
  const [rawData, setData] = useState(null)
  const R = REPORTS.find(r => r.key === rep)
  const [actFilter, setActFilter] = useState('')

  useEffect(() => {
    setData(null)
    let alive = true
    const forRep = rep
    api.get(R.url + (R.noDates ? '' : qs({ date_from: from, date_to: to })))
      .then(d => { if (alive) setData({ __rep: forRep, d }) })
      .catch(() => { if (alive) setData({ __rep: forRep, d: forRep === 'audit' ? [] : { rows: [], items: [] } }) })
    return () => { alive = false }
  }, [rep, from, to]) // eslint-disable-line

  // only draw data that belongs to the selected report (avoids a crash while the next report loads)
  const data = rawData && rawData.__rep === rep ? rawData.d : null
  let cols = [], rows = []
  if (data) {
    if (rep === 'sales') { rows = data.rows; cols = [{ key: 'date', label: 'Date' }, { key: 'bills', label: 'Bills' }, { key: 'gross', label: 'MRP value', money: 1 }, { key: 'discount', label: 'Discount', money: 1 }, { key: 'taxable', label: 'Taxable', money: 1 }, { key: 'gst', label: 'GST', money: 1 }, { key: 'net', label: 'Net sale', money: 1 }, { key: 'returns', label: 'Returns', money: 1 }, { key: 'cash', label: 'Cash', money: 1 }, { key: 'upi', label: 'UPI', money: 1 }, { key: 'card', label: 'Card', money: 1 }, { key: 'credit_due', label: 'Credit', money: 1 }] }
    if (rep === 'gst') { rows = data.by_rate; cols = [{ key: 'gst_rate', label: 'GST %' }, { key: 'taxable', label: 'Taxable value', money: 1 }, { key: 'cgst', label: 'CGST', money: 1 }, { key: 'sgst', label: 'SGST', money: 1 }, { key: 'total_tax', label: 'Total tax', money: 1 }] }
    if (['h1', 'x', 'rx'].includes(rep)) { rows = data.rows; cols = REG_COLS }
    if (rep === 'top') { rows = data.rows; cols = [{ key: 'medicine_name', label: 'Medicine' }, { key: 'qty', label: 'Qty sold' }, { key: 'amount', label: 'Amount', money: 1 }] }
    if (rep === 'profit') { rows = [...(data.rows || []), ...(data.items?.length ? [{ date: '— Item-wise —' }] : []), ...(data.items || []).map(i => ({ date: i.medicine_name, sale: i.sale, cost: i.cost, profit: i.profit, margin_pct: i.margin_pct, units: i.units }))]; cols = [{ key: 'date', label: 'Date / Medicine' }, { key: 'sale', label: 'Sale (excl. GST)', money: 1 }, { key: 'cost', label: 'Cost', money: 1 }, { key: 'profit', label: 'Profit', money: 1 }, { key: 'margin_pct', label: 'Margin %' }] }
    if (rep === 'valuation') { rows = data.items; cols = [{ key: 'medicine_name', label: 'Medicine' }, { key: 'manufacturer', label: 'Company' }, { key: 'stock_display', label: 'Stock' }, { key: 'value_cost', label: 'Value at cost', money: 1 }, { key: 'value_mrp', label: 'Value at MRP', money: 1 }] }
    if (rep === 'audit') { rows = (Array.isArray(data) ? data : []).filter(a => !actFilter || (a.action || '').includes(actFilter)); cols = [{ key: 'created_at', label: 'Time', dt: 1 }, { key: 'user_name', label: 'User' }, { key: 'action', label: 'Action' }, { key: 'details', label: 'Details' }] }
  }

  const esc = (v) => String(v ?? '').replace(/[&<>]/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[ch]))
  const printReport = () => {
    const head = `<h2>${esc(shop.name)}</h2><div>${esc(shop.address)} · DL: ${shop.drug_license_20 || ''} ${shop.drug_license_21 || ''}</div>
      <h3>${R.label}${R.noDates ? '' : ` — ${fmtDate(from)} to ${fmtDate(to)}`}</h3>`
    const tbl = `<table><tr>${cols.map(c => `<th>${c.label}</th>`).join('')}</tr>${rows.map(r => `<tr>${cols.map(c => `<td>${esc(r[c.key])}</td>`).join('')}</tr>`).join('')}</table>`
    printHTML(`<html><head><style>@page{size:A4 landscape;margin:10mm}body{font-family:Arial;font-size:11px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #888;padding:3px;text-align:left}th{background:#eee}</style></head><body>${head}${tbl}</body></html>`)
  }

  return (
    <div className="reports">
      <div className="card side-list">
        {REPORTS.filter(r => !r.perm || can(r.perm)).map(r => <button key={r.key} className={`btn block ${rep === r.key ? 'primary' : 'ghost'}`} onClick={() => setRep(r.key)}>{r.label}</button>)}
      </div>
      <div className="card grow">
        <div className="head-row">
          <h2>{R.label}</h2>
          <div className="inline">
            {!R.noDates && <><input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /><input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></>}
            <button className="btn" onClick={() => downloadCSV(`${rep}-${from}-${to}.csv`, rows, cols)}>⬇ Excel/CSV</button>
            <button className="btn" onClick={printReport}>🖨 Print</button>
          </div>
        </div>
        {rep === 'audit' && <div className="filters"><select value={actFilter} onChange={(e) => setActFilter(e.target.value)}>
          <option value="">All activity</option>{['SALE_CREATE', 'SALE_CANCEL', 'SALE_RETURN', 'DISCOUNT_APPROVED', 'EXPIRED_SOLD', 'BILL_BACKDATED', 'PURCHASE_CREATE', 'STOCK_ADJUST', 'SUPPLIER_RETURN', 'USER_', 'SHOP_SETTINGS', 'LOGIN', 'VOUCHER'].map(a => <option key={a} value={a}>{a.replace(/_/g, ' ').trim()}</option>)}</select></div>}
        {rep === 'h1' && <p className="info">Rule 65 of Drugs & Cosmetics Rules: record of every Schedule H1 sale (prescriber name & address, patient name, drug, quantity). Keep for 3 years and show to the Drug Inspector on demand.</p>}
        {rep === 'x' && <p className="info">Schedule X / NDPS: keep the prescription copy for 2 years. Scans attached to bills are stored with each sale.</p>}
        {!data ? <Loading /> : <>
          <Table rows={rows} cols={cols} />
          {rep === 'sales' && data.totals && <p><b>Total net sale: {inr(data.totals.net)}</b> · GST {inr(data.totals.gst)} · Returns {inr(data.totals.returns)}</p>}
          {rep === 'gst' && <p className="muted">Input GST on purchases in this period: <b>{inr(data.input_tax_on_purchases)}</b></p>}
          {rep === 'valuation' && <p><b>Total: {data.total_cost !== null ? `${inr(data.total_cost)} at cost · ` : ''}{inr(data.total_mrp)} at MRP</b></p>}
          {rep === 'profit' && data.totals && <p><b>Profit {inr(data.totals.profit)}</b> on sale {inr(data.totals.sale)} ({data.totals.margin_pct}% margin). <span className="muted">{data.note}</span></p>}
        </>}
      </div>
    </div>
  )
}
