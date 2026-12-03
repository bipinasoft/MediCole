import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react'
import { api } from '../api'
import { parseGS1, unitsDisplay } from '../utils'
import { Badge } from './ui'
import CameraScan, { cameraScanSupported } from './CameraScan'

/**
 * One box for both barcode scanners and typing.
 * - USB/Bluetooth barcode scanners work like a keyboard and press Enter at the end -> exact lookup.
 * - GS1 DataMatrix / QR codes (GTIN + batch + expiry) are understood automatically.
 * - Typing a name or composition shows suggestions (↑ ↓ Enter).
 */
const ScanBox = forwardRef(function ScanBox({ onPick, onNotFound, placeholder, autoFocus = true }, ref) {
  const [v, setV] = useState('')
  const [list, setList] = useState([])
  const [hi, setHi] = useState(0)
  const [busy, setBusy] = useState(false)
  const [cam, setCam] = useState(false)
  const inp = useRef(null)
  const timer = useRef(null)
  useImperativeHandle(ref, () => ({ focus: () => inp.current?.focus() }))

  useEffect(() => { if (autoFocus) inp.current?.focus() }, [autoFocus])

  const search = async (q) => {
    try { setList(await api.get(`/api/medicines/search?q=${encodeURIComponent(q)}`)); setHi(0) } catch { setList([]) }
  }

  const onChange = (e) => {
    const val = e.target.value
    setV(val)
    clearTimeout(timer.current)
    if (val.trim().length >= 2 && !/^[\d\x1d()]+$/.test(val.trim())) timer.current = setTimeout(() => search(val.trim()), 250)
    else setList([])
  }

  const pick = (m, extra = {}) => {
    setV(''); setList([])
    onPick(m, extra)
    setTimeout(() => inp.current?.focus(), 0)
  }

  const resolve = async (override) => {
    const raw = (typeof override === 'string' ? override : v).trim()
    if (!raw) return
    clearTimeout(timer.current)
    if (typeof override !== 'string' && list.length && list[hi] && !/^\d{6,}$/.test(raw)) return pick(list[hi])
    const gs1 = parseGS1(raw)
    const code = gs1 ? gs1.ean13 : raw
    setBusy(true)
    try {
      if (gs1 || /^\d{6,}$/.test(code)) {
        try {
          const m = await api.get(`/api/medicines/barcode/${encodeURIComponent(code)}`)
          return pick(m, { gs1 })
        } catch (e) {
          if (gs1 && gs1.gtin !== code) {
            try { return pick(await api.get(`/api/medicines/barcode/${gs1.gtin}`), { gs1 }) } catch { /* fallthrough */ }
          }
          setV('')
          onNotFound?.(code, gs1)
          return
        }
      }
      const res = await api.get(`/api/medicines/search?q=${encodeURIComponent(raw)}`)
      if (res.length === 1) return pick(res[0])
      if (!res.length) { onNotFound?.(raw, null); setV(''); return }
      setList(res); setHi(0)
    } finally { setBusy(false) }
  }

  const onKey = (e) => {
    if (e.key === 'Enter') { e.preventDefault(); resolve() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setHi(h => Math.min(h + 1, list.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setHi(h => Math.max(h - 1, 0)) }
    else if (e.key === 'Escape') { setList([]) }
  }

  return (
    <div className="scanbox">
      <span className="scan-ico">{busy ? '⏳' : '🔍'}</span>
      <input ref={inp} value={v} onChange={onChange} onKeyDown={onKey}
        placeholder={placeholder || 'Scan barcode or type medicine name / salt…'} />
      {cameraScanSupported() && <button type="button" className="cam-btn" title="Scan with camera" onClick={() => setCam(true)}>📷</button>}
      {cam && <CameraScan onClose={() => setCam(false)} onCode={(code) => { setCam(false); resolve(code) }} />}
      {list.length > 0 && (
        <div className="suggest">
          {list.map((m, i) => (
            <div key={m.id} className={`sg ${i === hi ? 'hi' : ''}`} onMouseDown={(e) => { e.preventDefault(); pick(m) }} onMouseEnter={() => setHi(i)}>
              <div>
                <b>{m.name}</b> {m.requires_rx && <Badge color="red">Rx {m.schedule}</Badge>}
                <div className="muted small">{m.generic_name} · {m.manufacturer}</div>
              </div>
              <div className={`r ${m.stock_units ? '' : 'red-t'}`}>
                {m.stock_units ? unitsDisplay(m.stock_units, m.units_per_pack, m.pack_label) : 'No stock'}
                {m.rack_location && <div className="muted small">Rack {m.rack_location}</div>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
})

export default ScanBox
