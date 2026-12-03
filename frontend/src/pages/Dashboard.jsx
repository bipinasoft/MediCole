import { Link } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { ExpiryBadge, Loading, useAsync } from '../components/ui'
import { fmtExpiry, inr, openWhatsApp } from '../utils'

export default function Dashboard() {
  const { can, shop } = useAuth()
  const { data, loading } = useAsync(() => api.get('/api/reports/dashboard'), [shop?.id])
  const alerts = useAsync(() => api.get('/api/stock/alerts/expiry'), [shop?.id])
  if (loading || !data) return <Loading />
  const max = Math.max(...data.trend.map(t => t.amount), 1)
  const sellFirst = (alerts.data?.groups?.CRITICAL || []).slice(0, 8)

  return (
    <div>
      <div className="quick">
        {can('billing') && <Link to="/billing" className="quick-btn green">🧾<b>New Bill</b><small>F2</small></Link>}
        {can('stock_in') && <Link to="/stock-in" className="quick-btn blue">📦<b>Stock In</b><small>F3</small></Link>}
        <Link to="/stock" className="quick-btn gray">📊<b>Balance Stock</b><small>F4</small></Link>
        <Link to="/expiry" className="quick-btn orange">⏰<b>Expiry Alerts</b><small>F6</small></Link>
      </div>

      <div className="stats">
        <div className="stat"><small>Today's sale</small><b>{inr(data.today.sales)}</b><span>{data.today.bills} bills</span></div>
        <div className="stat"><small>Returns today</small><b>{inr(data.today.returns)}</b></div>
        <Link to="/expiry" className="stat red"><small>Expired (remove from shelf)</small><b>{data.expiry.expired}</b><span>batches</span></Link>
        <Link to="/expiry" className="stat orange"><small>Sell first (≤ {data.expiry.near_expiry_days} days)</small><b>{data.expiry.critical}</b><span>batches</span></Link>
        <Link to="/expiry" className="stat yellow"><small>Expiring ≤ {data.expiry.expiry_alert_days} days</small><b>{data.expiry.warning}</b><span>batches</span></Link>
        <Link to="/stock?low=1" className="stat blue"><small>Low stock – reorder</small><b>{data.low_stock}</b><span>medicines</span></Link>
      </div>

      <div className="grid2">
        <div className="card">
          <h3>Last 7 days sale</h3>
          <div className="bars">
            {data.trend.map(t => (
              <div key={t.date} className="bar" title={inr(t.amount)}>
                <div style={{ height: `${(t.amount / max) * 100}%` }} />
                <small>{t.date.slice(8)}/{t.date.slice(5, 7)}</small>
              </div>
            ))}
          </div>
          {data.today.by_mode && <p className="muted">Today: {Object.entries(data.today.by_mode).map(([k, v]) => `${k} ${inr(v)}`).join(' · ') || '—'}</p>}
          {can('reports') && <button className="btn small wa" onClick={async () => {
            try { const r = await api.get('/api/notify/share/DAILY_COLLECTION'); openWhatsApp(r.owner_phone || '', r.text) } catch (e) { alert(e.message) }
          }}>Send today's collection on WhatsApp</button>}
        </div>
        <div className="card">
          <h3>⚡ Sell these first <small className="muted">(expiring soon – suggest to customers)</small></h3>
          {sellFirst.length === 0 ? <p className="muted">Nothing expiring in the next {data.expiry.near_expiry_days} days 👍</p> :
            <table className="tbl compact">
              <thead><tr><th>Medicine</th><th>Batch</th><th>Exp</th><th>Qty</th><th></th></tr></thead>
              <tbody>{sellFirst.map(r => (
                <tr key={r.batch_id}><td>{r.medicine_name}<br /><small className="muted">{r.rack_location}</small></td><td>{r.batch_no}</td>
                  <td>{fmtExpiry(r.expiry_date)}</td><td>{r.qty_display}</td><td><ExpiryBadge status="CRITICAL" days={r.days_left} /></td></tr>
              ))}</tbody>
            </table>}
        </div>
      </div>
    </div>
  )
}
