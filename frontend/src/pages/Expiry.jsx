import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { buildDocHTML, printHTML } from '../components/printBill'
import { Badge, Confirm, Loading, useAsync, useToast } from '../components/ui'
import { downloadCSV, fmtDate, fmtExpiry, inr, openWhatsApp } from '../utils'

const SECTIONS = [
  { key: 'EXPIRED', title: '🛑 Expired – remove from shelf, do NOT sell', cls: 'red', tip: 'Send for expiry return to the party (supplier) or write off.' },
  { key: 'CRITICAL', title: '⚡ Sell first', cls: 'orange', tip: 'Offer these first to customers. Billing picks these batches automatically (first-expiry-first-out). Or send for expiry return before the party\'s deadline.' },
  { key: 'WARNING', title: '⏰ Expiring soon', cls: 'yellow', tip: 'Plan to sell or return before expiry. Avoid re-ordering these.' },
]

export default function Expiry() {
  const { can, shop } = useAuth()
  const toast = useToast()
  const { data, loading, reload } = useAsync(() => api.get('/api/stock/alerts/expiry'), [])
  const [view, setView] = useState('party')
  const [sel, setSel] = useState([])
  const [confirm, setConfirm] = useState(null)
  const [returns, setReturns] = useState([])
  const loadReturns = () => can('stock_adjust') && api.get('/api/stock/supplier-returns').then(setReturns).catch(() => {})
  useEffect(() => { loadReturns() }, []) // eslint-disable-line

  const all = useMemo(() => data ? [...data.groups.EXPIRED.map(r => ({ ...r, st: 'EXPIRED' })),
    ...data.groups.CRITICAL.map(r => ({ ...r, st: 'CRITICAL' })), ...data.groups.WARNING.map(r => ({ ...r, st: 'WARNING' }))] : [], [data])
  const byParty = useMemo(() => {
    const g = {}
    all.forEach(r => {
      const k = r.supplier_id || 'none'
      g[k] = g[k] || { supplier_id: r.supplier_id, name: r.supplier_name, phone: r.supplier_phone, rows: [], value: 0, cost: 0 }
      g[k].rows.push(r); g[k].value += r.value; g[k].cost += r.value_cost || 0
    })
    return Object.values(g).sort((a, b) => b.value - a.value)
  }, [all])

  if (loading || !data) return <Loading />

  const toggle = (id) => setSel(s => s.includes(id) ? s.filter(x => x !== id) : [...s, id])
  const days = { CRITICAL: `within ${data.near_expiry_days} days`, WARNING: `within ${data.expiry_alert_days} days`, EXPIRED: '' }

  const writeOff = async () => {
    setConfirm(null)
    try {
      const r = await api.post('/api/stock/expired/remove', { batch_ids: sel, reason: 'EXPIRY_WRITE_OFF' })
      toast.ok(`${r.removed_batches} batches written off`); setSel([]); reload()
    } catch (e) { toast.error(e.message) }
  }

  const sendReturn = async (party, rows) => {
    try {
      const r = await api.post('/api/stock/supplier-returns', { supplier_id: party.supplier_id, return_type: 'EXPIRY',
        items: rows.map(x => ({ batch_id: x.batch_id })) })
      toast.ok(`Expiry return ${r.return_no} created – stock removed`)
      printDebitNote(r)
      setSel([]); reload(); loadReturns()
    } catch (e) { toast.error(e.message) }
  }

  const printDebitNote = (r) => printHTML(buildDocHTML({
    title: 'EXPIRY RETURN / DEBIT NOTE', shop, party: r.supplier_name, number: r.return_no, date: fmtDate(r.created_at),
    columns: [{ key: 'medicine_name', label: 'Medicine' }, { key: 'batch_no', label: 'Batch' }, { key: 'exp', label: 'Expiry' },
      { key: 'qty', label: 'Qty', r: true }, { key: 'mrp', label: 'MRP', r: true }, { key: 'purchase_rate', label: 'Rate', r: true }, { key: 'amount', label: 'Amount', r: true }],
    rows: r.items.map(i => ({ ...i, exp: fmtExpiry(i.expiry_date), qty: i.units_per_pack > 1 ? `${Math.floor(i.qty_units / i.units_per_pack)}${i.qty_units % i.units_per_pack ? '+' + (i.qty_units % i.units_per_pack) : ''}` : i.qty_units })),
    total: r.amount, totalLabel: 'Total (at purchase rate)', note: 'Please issue credit note against these expiry / near-expiry goods.',
  }))

  const waParty = (party) => {
    const lines = [`*${shop.name}* – expiry return list`, `Party: ${party.name}`, '']
    party.rows.forEach(r => lines.push(`• ${r.medicine_name} B:${r.batch_no} Exp ${fmtExpiry(r.expiry_date)} Qty ${r.qty_display}`))
    lines.push('', 'Please arrange pickup and credit note.')
    openWhatsApp(party.phone, lines.join('\n'))
  }
  const waAll = async () => {
    try { const r = await api.get('/api/notify/share/NEAR_EXPIRY'); openWhatsApp(r.owner_phone || '', r.text) } catch (e) { toast.error(e.message) }
  }

  return (
    <div>
      <div className="stats">
        {SECTIONS.map(s => (
          <div key={s.key} className={`stat ${s.cls}`}><small>{s.title.split(' – ')[0]} {days[s.key]}</small>
            <b>{data.groups[s.key].length}</b><span>{inr(data.totals[s.key])} at MRP</span></div>
        ))}
      </div>
      <div className="card">
        <div className="head-row">
          <div className="tabs">
            <button className={view === 'party' ? 'on' : ''} onClick={() => setView('party')}>Party-wise (expiry return)</button>
            <button className={view === 'status' ? 'on' : ''} onClick={() => setView('status')}>By expiry status</button>
            {can('stock_adjust') && <button className={view === 'returns' ? 'on' : ''} onClick={() => setView('returns')}>Returns sent ({returns.length})</button>}
          </div>
          <div className="inline">
            <button className="btn small wa" onClick={waAll}>Share list on WhatsApp</button>
            <button className="btn small" onClick={() => downloadCSV('near-expiry-party-wise.csv', all, [
              { key: 'supplier_name', label: 'Party' }, { key: 'medicine_name', label: 'Medicine' }, { key: 'batch_no', label: 'Batch' },
              { key: 'expiry_date', label: 'Expiry' }, { key: 'days_left', label: 'Days left' }, { key: 'qty_display', label: 'Qty' }, { key: 'value', label: 'Value (MRP)' }])}>⬇ Excel/CSV</button>
          </div>
        </div>

        {view === 'party' && (byParty.length === 0 ? <p className="muted">Nothing expiring 👍</p> : byParty.map(p => {
          const selected = p.rows.filter(r => sel.includes(r.batch_id))
          return (
            <div key={p.supplier_id || 'none'} className="party-block">
              <div className="head-row">
                <h3>{p.name} <small className="muted">{p.rows.length} batches · {inr(p.value)} at MRP{p.cost ? ` · ${inr(p.cost)} at cost` : ''}</small></h3>
                <div className="inline">
                  <button className="btn small wa" onClick={() => waParty(p)}>WhatsApp party</button>
                  {can('stock_adjust') && <button className="btn small primary" disabled={!selected.length}
                    onClick={() => sendReturn(p, selected)}>Send for expiry return ({selected.length})</button>}
                </div>
              </div>
              <table className="tbl compact">
                <thead><tr>{can('stock_adjust') && <th><input type="checkbox" checked={selected.length === p.rows.length}
                  onChange={(e) => setSel(s => e.target.checked ? [...new Set([...s, ...p.rows.map(r => r.batch_id)])] : s.filter(x => !p.rows.some(r => r.batch_id === x)))} /></th>}
                  <th>Medicine</th><th>Batch</th><th>Expiry</th><th>Status</th><th className="r">Qty</th><th className="r">Value</th><th>Rack</th></tr></thead>
                <tbody>{p.rows.map(r => (
                  <tr key={r.batch_id} className={r.st === 'EXPIRED' ? 'row-red' : r.st === 'CRITICAL' ? 'row-orange' : ''}>
                    {can('stock_adjust') && <td><input type="checkbox" checked={sel.includes(r.batch_id)} onChange={() => toggle(r.batch_id)} /></td>}
                    <td><b>{r.medicine_name}</b><div className="muted small">{r.generic_name}</div></td>
                    <td>{r.batch_no}</td><td>{fmtExpiry(r.expiry_date)}</td>
                    <td>{r.days_left < 0 ? <Badge color="red">Expired {-r.days_left}d ago</Badge> : <Badge color={r.st === 'CRITICAL' ? 'orange' : 'yellow'}>{r.days_left} days</Badge>}</td>
                    <td className="r">{r.qty_display}</td><td className="r">{inr(r.value)}</td><td>{r.rack_location}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )
        }))}

        {view === 'status' && SECTIONS.map(s => (
          <div key={s.key} className={`party-block border-${s.cls}`}>
            <div className="head-row">
              <h3>{s.title} <small className="muted">{days[s.key]}</small></h3>
              {s.key === 'EXPIRED' && can('stock_adjust') && data.groups.EXPIRED.length > 0 && (
                <div className="inline">
                  <button className="btn small" onClick={() => setSel(data.groups.EXPIRED.map(r => r.batch_id))}>Select all</button>
                  <button className="btn small danger" disabled={!sel.length} onClick={() => setConfirm(true)}>Write off ({sel.length})</button>
                </div>
              )}
            </div>
            <p className="muted">{s.tip}</p>
            {data.groups[s.key].length === 0 ? <p className="muted">Nothing here 👍</p> : (
              <table className="tbl compact">
                <thead><tr>{s.key === 'EXPIRED' && can('stock_adjust') && <th></th>}<th>Medicine</th><th>Party</th><th>Batch</th><th>Expiry</th><th>Days</th><th className="r">Qty</th><th className="r">Value</th><th>Rack</th></tr></thead>
                <tbody>{data.groups[s.key].map(r => (
                  <tr key={r.batch_id}>
                    {s.key === 'EXPIRED' && can('stock_adjust') && <td><input type="checkbox" checked={sel.includes(r.batch_id)} onChange={() => toggle(r.batch_id)} /></td>}
                    <td><b>{r.medicine_name}</b></td><td>{r.supplier_name}</td>
                    <td>{r.batch_no}</td><td>{fmtExpiry(r.expiry_date)}</td>
                    <td className={r.days_left < 0 ? 'red-t' : ''}>{r.days_left < 0 ? `${-r.days_left} days ago` : `${r.days_left} days`}</td>
                    <td className="r">{r.qty_display}</td><td className="r">{inr(r.value)}</td><td>{r.rack_location}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </div>
        ))}

        {view === 'returns' && <SupplierReturns rows={returns} onPrint={printDebitNote} onChanged={loadReturns} />}
      </div>
      {confirm && <Confirm danger yesLabel="Yes, write off" onNo={() => setConfirm(null)} onYes={writeOff}
        text={`Write off ${sel.length} expired batches (remove from stock)?`} />}
    </div>
  )
}

function SupplierReturns({ rows, onPrint, onChanged }) {
  const toast = useToast()
  const credit = async (r) => {
    try { await api.put(`/api/stock/supplier-returns/${r.id}`, { status: 'CREDIT_RECEIVED', credit_note_no: null }); toast.ok('Marked credit received'); onChanged() }
    catch (e) { toast.error(e.message) }
  }
  return (
    <table className="tbl">
      <thead><tr><th>Date</th><th>No.</th><th>Party</th><th className="r">Items</th><th className="r">Amount</th><th>Status</th><th></th></tr></thead>
      <tbody>{rows.map(r => (
        <tr key={r.id}><td>{fmtDate(r.created_at)}</td><td>{r.return_no}</td><td>{r.supplier_name}</td><td className="r">{r.items.length}</td>
          <td className="r">{inr(r.amount)}</td><td><Badge color={r.status === 'CREDIT_RECEIVED' ? 'green' : 'yellow'}>{r.status === 'CREDIT_RECEIVED' ? 'Credit received' : 'Sent'}</Badge></td>
          <td className="nowrap"><button className="btn small ghost" onClick={() => onPrint(r)}>🖨 Print</button>
            {r.status !== 'CREDIT_RECEIVED' && <button className="btn small ghost" onClick={() => credit(r)}>Credit received</button>}</td></tr>
      ))}</tbody>
    </table>
  )
}
