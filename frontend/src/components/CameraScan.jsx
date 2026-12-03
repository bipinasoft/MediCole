import { useEffect, useRef, useState } from 'react'
import { Modal } from './ui'

/** Scan barcodes / QR / DataMatrix with the phone or laptop camera (Chrome / Edge / Android). */
export const cameraScanSupported = () => typeof window !== 'undefined' && 'BarcodeDetector' in window && !!navigator.mediaDevices?.getUserMedia

export default function CameraScan({ onCode, onClose }) {
  const video = useRef(null)
  const [err, setErr] = useState('')
  const cb = useRef(onCode)
  cb.current = onCode
  useEffect(() => {
    let stream, timer, stopped = false
    const start = async () => {
      try {
        const formats = await window.BarcodeDetector.getSupportedFormats()
        const want = ['ean_13', 'ean_8', 'code_128', 'code_39', 'upc_a', 'upc_e', 'qr_code', 'data_matrix', 'itf'].filter(f => formats.includes(f))
        const detector = new window.BarcodeDetector({ formats: want })
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } })
        video.current.srcObject = stream
        await video.current.play()
        const tick = async () => {
          if (stopped) return
          try {
            const codes = await detector.detect(video.current)
            if (codes.length) { stopped = true; cb.current(codes[0].rawValue); return }
          } catch { /* frame not ready */ }
          timer = setTimeout(tick, 250)
        }
        tick()
      } catch (e) {
        setErr('Camera not available. Allow camera permission, or use a barcode scanner. (' + e.message + ')')
      }
    }
    start()
    return () => { stopped = true; clearTimeout(timer); stream?.getTracks().forEach(t => t.stop()) }
  }, [])
  return (
    <Modal title="Scan with camera" onClose={onClose}>
      {err ? <div className="alert">{err}</div> : <p className="muted">Hold the barcode / QR code in front of the camera.</p>}
      <video ref={video} className="cam" playsInline muted />
    </Modal>
  )
}
