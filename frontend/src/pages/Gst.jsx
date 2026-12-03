import { useEffect, useState } from 'react'
import { api, qs } from '../api'
import { useAuth } from '../auth'
import { Loading, useToast } from '../components/ui'
import { todayISO } from '../utils'

const REPORTS = [
  { key: 'gstr1', label: 'GSTR-1 (sales)', hint: 'B2B, B2C (small), HSN summary, credit notes and document summary – give this Excel to your CA.' },
  { key: 'gstr3b', label: 'GSTR-3B summary', hint: 'Outward tax and input tax credit (ITC) from purchases entered here.' },
  { key: 'gstr2b', label: 'Purchase register (match GSTR-2B)', hint: 'Compare with GSTR-2B downloaded from the GST portal. Missing bills → ask the supplier to file.' },
  { key: 'bill-wise', label: 'Tax by bill', hint: 'Every bill with taxable value, CGST and SGST.' },
  { key: 'date-wise', label: 'Tax by date', hint: 'Day-wise taxable value, CGST and SGST.' },
]
const monthStart = () => todayISO().slice(0, 8) + '01'

export default function Gst() {
  const { has } = useAuth()
  const toast = useToast()
  const [rep, setRep] = useState('gstr1')
  const [from, setFrom] = useState(monthStart())
  const [to, setTo] = useState(todayISO())
  const [data, setData] = useState(null)
  const R = REPORTS.find(r => r.key === rep)

  useEffect(() => {
    if (!has('gst_reports')) return
    setData(null)
    api.get(`/api/gst/${rep}` + qs({ date_from: from, date_to: to })).then(setData).catch(e => { toast.error(e.message); setData({ sheets: {} }) })
  }, [rep, from, to]) // eslint-disable-line

  if (!has('gst_reports')) return <div className="card"><h2>GST reports</h2><p>GST reports are available in the <b>Basic</b> plan and above. Ask your administrator to upgrade.</p></div>
  const excel = () => api.download(`/api/gst/${rep}` + qs({ date_from: from, date_to: to, format: 'xlsx' }), `${rep}_${from}_${to}.xlsx`).catch(e => toast.error(e.message))

  return (
    <div className="reports">
      <div className="card side-list">
        {REPORTS.map(r => <button key={r.key} className={`btn block ${rep === r.key ? 'primary' : 'ghost'}`} onClick={() => setRep(r.key)}>{r.label}</button>)}
      </div>
      <div className="card grow">
        <div className="head-row">
          <h2>{R.label}</h2>
          <div className="inline">
            <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /><input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
            <button className="btn primary" onClick={excel}>⬇ Excel for CA</button>
          </div>
        </div>
        <p className="info">{R.hint} All sales are treated as within your state (CGST + SGST).</p>
        {data?.note && <p className="muted">{data.note}</p>}
        {!data ? <Loading /> : Object.entries(data.sheets || {}).map(([name, sh]) => (
          <div key={name} className="tbl-wrap">
            <h4>{name.toUpperCase().replace('_', ' ')} <small className="muted">({sh.rows.length} rows)</small></h4>
            {sh.rows.length === 0 ? <p className="muted">No data</p> : (
              <table className="tbl compact"><thead><tr>{sh.headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
                <tbody>{sh.rows.slice(0, 300).map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody></table>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
