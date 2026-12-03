import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { buildBillHTML, printHTML } from '../components/printBill'

/** Public bill view from the WhatsApp link: /#/bill/<token> */
export default function PublicBill() {
  const { token } = useParams()
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { fetch(`/api/public/bill/${token}`).then(r => r.ok ? r.json() : Promise.reject()).then(setData).catch(() => setErr('Bill not found')) }, [token])
  if (err) return <div className="public"><div className="login-card"><h2>{err}</h2></div></div>
  if (!data) return <div className="public"><p>Loading…</p></div>
  const html = buildBillHTML(data.sale, data.shop, 'a4')
  return (
    <div className="public bill-public">
      <div className="inline" style={{ justifyContent: 'center', margin: 10 }}>
        <button className="btn primary" onClick={() => printHTML(html)}>🖨 Print / Save as PDF</button>
      </div>
      <iframe title="bill" srcDoc={html} className="bill-frame" />
    </div>
  )
}
