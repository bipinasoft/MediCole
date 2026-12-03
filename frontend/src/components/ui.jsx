import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

// ---------- toast messages
const ToastCtx = createContext(null)
export function ToastProvider({ children }) {
  const [items, setItems] = useState([])
  const push = useCallback((msg, type = 'ok', ms = 3500) => {
    const id = Math.random()
    setItems(i => [...i, { id, msg, type }])
    setTimeout(() => setItems(i => i.filter(t => t.id !== id)), ms)
  }, [])
  const toast = useMemo(() => ({ ok: (m) => push(m, 'ok'), error: (m) => push(m, 'error', 6000), warn: (m) => push(m, 'warn', 5000) }), [push])
  return (
    <ToastCtx.Provider value={toast}>
      {children}
      <div className="toasts">
        {items.map(t => <div key={t.id} className={`toast ${t.type}`}>{t.msg}</div>)}
      </div>
    </ToastCtx.Provider>
  )
}
export const useToast = () => useContext(ToastCtx)

// ---------- modal
export function Modal({ title, onClose, children, footer, wide }) {
  useEffect(() => {
    const k = (e) => { if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose?.() }}>
      <div className={`modal ${wide ? 'wide' : ''}`}>
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="btn ghost" onClick={onClose} title="Close (Esc)">✕</button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

export function Badge({ color = 'gray', children, title }) {
  return <span className={`badge ${color}`} title={title}>{children}</span>
}

export function ExpiryBadge({ status, days }) {
  // MediCole expiry statuses – same meaning everywhere in the product
  if (status === 'EXPIRED') return <Badge color="red">Expired</Badge>
  if (status === 'CRITICAL') return <Badge color="orange" title="Sell this batch first">Sell first · {days} days</Badge>
  if (status === 'WARNING') return <Badge color="yellow">Expiring soon · {days} days</Badge>
  return <Badge color="green">Good</Badge>
}

export function Field({ label, children, hint, required }) {
  return (
    <label className="field">
      <span>{label}{required && <b className="req"> *</b>}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  )
}

export function Empty({ children }) { return <div className="empty">{children}</div> }

export function Loading() { return <div className="empty">Loading…</div> }

export function Confirm({ text, onYes, onNo, yesLabel = 'Yes', danger }) {
  return (
    <Modal title="Please confirm" onClose={onNo}
      footer={<><button className="btn" onClick={onNo}>No</button>
        <button className={`btn ${danger ? 'danger' : 'primary'}`} onClick={onYes} autoFocus>{yesLabel}</button></>}>
      <p style={{ fontSize: 17 }}>{text}</p>
    </Modal>
  )
}

export function useAsync(fn, deps = []) {
  const [state, setState] = useState({ data: null, loading: true, error: null })
  const run = useCallback(async () => {
    setState(s => ({ ...s, loading: true }))
    try { setState({ data: await fn(), loading: false, error: null }) }
    catch (e) { setState({ data: null, loading: false, error: e.message }) }
  }, deps) // eslint-disable-line
  useEffect(() => { run() }, [run])
  return { ...state, reload: run }
}
