// ---------- formatting helpers (Indian style)
export const inr = (n) => '₹' + Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const num = (n) => Number(n || 0).toLocaleString('en-IN')

export function fmtDate(d) {
  if (!d) return ''
  const dt = typeof d === 'string' ? new Date(d.length <= 10 ? d + 'T00:00:00' : d + (d.endsWith('Z') || d.includes('+') ? '' : 'Z')) : d
  return dt.toLocaleDateString('en-IN', { day: '2-digit', month: '2-digit', year: 'numeric' })
}
export function fmtDateTime(d) {
  if (!d) return ''
  const dt = new Date(d + (d.endsWith('Z') || d.includes('+') ? '' : 'Z'))
  return dt.toLocaleString('en-IN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}
export function fmtExpiry(d) { // medicine labels use MM/YY
  if (!d) return ''
  const [y, m] = d.split('-')
  return `${m}/${y.slice(2)}`
}
export function todayISO() {
  const d = new Date()
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}
export function daysAgoISO(n) {
  const d = new Date(Date.now() - n * 86400000)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

// "11/26", "11/2026", "2026-11", "112026" -> last day of that month (ISO). Labels mean "valid till end of month".
export function parseExpiry(input) {
  if (!input) return null
  const s = String(input).trim()
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s
  let m, y
  let mt = s.match(/^(\d{1,2})[\/\-. ](\d{2}|\d{4})$/)
  if (mt) { m = +mt[1]; y = +mt[2] }
  else if ((mt = s.match(/^(\d{4})-(\d{1,2})$/))) { y = +mt[1]; m = +mt[2] }
  else if ((mt = s.match(/^(\d{2})(\d{2}|\d{4})$/))) { m = +mt[1]; y = +mt[2] }
  else return null
  if (y < 100) y += 2000
  if (m < 1 || m > 12) return null
  const last = new Date(y, m, 0).getDate()
  return `${y}-${String(m).padStart(2, '0')}-${String(last).padStart(2, '0')}`
}

export function unitsDisplay(units, perPack, packLabel = 'Strip') {
  perPack = Math.max(+perPack || 1, 1)
  units = +units || 0
  if (perPack === 1) return `${units}`
  const packs = Math.floor(units / perPack), loose = units % perPack
  return loose ? `${packs} ${packLabel} + ${loose}` : `${packs} ${packLabel}`
}

// ---------- GS1 barcode parsing (DataMatrix / QR on Indian medicine packs)
// Supports "(01)08901234500011(17)271130(10)AB123(21)XYZ" and raw strings with FNC1/GS (\x1d) separators.
export function parseGS1(raw) {
  if (!raw) return null
  let s = String(raw).replace(/^\]d2|^\]Q3|^\]C1/, '')
  const out = {}
  if (s.includes('(')) {
    const re = /\((\d{2,4})\)([^(]*)/g
    let m
    while ((m = re.exec(s))) out[m[1]] = m[2].trim()
  } else {
    if (!/^01\d{14}/.test(s)) return null
    const GS = '\x1d'
    const fixed = { '01': 14, '11': 6, '13': 6, '15': 6, '17': 6 }
    let i = 0
    while (i < s.length) {
      const ai = s.slice(i, i + 2)
      i += 2
      if (fixed[ai]) { out[ai] = s.slice(i, i + fixed[ai]); i += fixed[ai] }
      else {
        let end = s.indexOf(GS, i)
        if (end === -1) end = s.length
        out[ai] = s.slice(i, end)
        i = end + 1
      }
    }
  }
  if (!out['01']) return null
  const yymmdd = (v) => {
    if (!v || v.length !== 6) return null
    const y = 2000 + +v.slice(0, 2), m = +v.slice(2, 4)
    let d = +v.slice(4, 6)
    if (d === 0) d = new Date(y, m, 0).getDate()
    return `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
  }
  return {
    gtin: out['01'], ean13: out['01'].startsWith('0') ? out['01'].slice(1) : out['01'],
    batch: out['10'] || null, expiry: yymmdd(out['17']), mfg: yymmdd(out['11']), serial: out['21'] || null,
  }
}

// ---------- amount in words (Indian numbering)
const ones = ['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve',
  'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen']
const tens = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety']
function two(n) { return n < 20 ? ones[n] : tens[Math.floor(n / 10)] + (n % 10 ? ' ' + ones[n % 10] : '') }
function three(n) { return (n >= 100 ? ones[Math.floor(n / 100)] + ' Hundred' + (n % 100 ? ' ' : '') : '') + (n % 100 ? two(n % 100) : '') }
export function amountInWords(amount) {
  let n = Math.round(Number(amount || 0))
  if (n === 0) return 'Rupees Zero Only'
  const parts = []
  const crore = Math.floor(n / 10000000); n %= 10000000
  const lakh = Math.floor(n / 100000); n %= 100000
  const thousand = Math.floor(n / 1000); n %= 1000
  if (crore) parts.push(three(crore) + ' Crore')
  if (lakh) parts.push(two(lakh) + ' Lakh')
  if (thousand) parts.push(two(thousand) + ' Thousand')
  if (n) parts.push(three(n))
  return 'Rupees ' + parts.join(' ') + ' Only'
}

// ---------- CSV export
export function downloadCSV(filename, rows, columns) {
  if (!rows?.length) return
  const cols = columns || Object.keys(rows[0]).map(k => ({ key: k, label: k }))
  const esc = (v) => { const s = v === null || v === undefined ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const csv = [cols.map(c => esc(c.label)).join(',')].concat(rows.map(r => cols.map(c => esc(r[c.key])).join(','))).join('\n')
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

export const SCHEDULE_COLORS = { OTC: 'gray', G: 'blue', H: 'orange', H1: 'red', X: 'purple', NDPS: 'purple' }
export const RX = ['H', 'H1', 'X', 'NDPS']
export const STATUS_LABEL = { EXPIRED: 'Expired', CRITICAL: 'Sell first', WARNING: 'Expiring soon', OK: 'Good' }

// ---------- WhatsApp click-to-chat (works on phone & computer, no setup)
export function waNumber(phone) {
  const d = String(phone || '').replace(/\D/g, '')
  if (d.length === 10) return '91' + d
  return d.length >= 11 ? d : ''
}
export function waLink(phone, text) {
  const n = waNumber(phone)
  return `https://wa.me/${n}?text=${encodeURIComponent(text || '')}`
}
export function openWhatsApp(phone, text) {
  window.open(waLink(phone, text), '_blank')
}
export function billWhatsAppText(sale, shop) {
  const lines = [`Thank you for shopping at *${shop.name}*`, `Bill: ${sale.bill_no}  Date: ${fmtDate(sale.bill_date)}`]
  ;(sale.items || []).slice(0, 15).forEach(i => lines.push(`• ${i.medicine_name} x ${i.units_per_pack > 1 ? unitsDisplay(i.qty_units, i.units_per_pack, '') : i.qty_units} = ${inr(i.amount)}`))
  if ((sale.items || []).length > 15) lines.push(`…and ${sale.items.length - 15} more`)
  lines.push(`*Total: ${inr(sale.net_amount)}*`)
  const saved = (sale.item_discount || 0) + (sale.bill_discount || 0) + (sale.loyalty_discount || 0)
  if (saved > 0.5) lines.push(`You saved ${inr(saved)}`)
  if (sale.loyalty_earned_points > 0) lines.push(`Loyalty points earned: ${sale.loyalty_earned_points}`)
  if (sale.public_url) lines.push(`View/download bill: ${sale.public_url}`)
  if (shop.phone) lines.push(`Call us: ${shop.phone}`)
  return lines.join('\n')
}

// ---------- Code 128 (B) barcode as SVG – for shelf & barcode labels
const C128 = ['212222','222122','222221','121223','121322','131222','122213','122312','132212','221213','221312','231212','112232','122132','122231','113222','123122','123221','223211','221132','221231','213212','223112','312131','311222','321122','321221','312212','322112','322211','212123','212321','232121','111323','131123','131321','112313','132113','132311','211313','231113','231311','112133','112331','132131','113123','113321','133121','313121','211331','231131','213113','213311','213131','311123','311321','331121','312113','312311','332111','314111','221411','431111','111224','111422','121124','121421','141122','141221','112214','112412','122114','122411','142112','142211','241211','221114','413111','241112','134111','111242','121142','121241','114212','124112','124211','411212','421112','421211','212141','214121','412121','111143','111341','131141','114113','114311','411113','411311','113141','114131','311141','411131','211412','211214','211232','2331112']
export function code128Svg(text, { height = 40, module = 1.4 } = {}) {
  const s = String(text || '').replace(/[^\x20-\x7e]/g, '')
  const codes = [104]
  for (const ch of s) codes.push(ch.charCodeAt(0) - 32)
  let sum = 104
  codes.slice(1).forEach((c, i) => { sum += c * (i + 1) })
  codes.push(sum % 103, 106)
  let x = 10 * module, bars = ''
  codes.forEach(c => {
    const pat = C128[c]
    for (let i = 0; i < pat.length; i++) {
      const w = +pat[i] * module
      if (i % 2 === 0) bars += `<rect x="${x.toFixed(2)}" y="0" width="${w.toFixed(2)}" height="${height}"/>`
      x += w
    }
  })
  const width = x + 10 * module
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width.toFixed(0)}" height="${height}" viewBox="0 0 ${width.toFixed(2)} ${height}"><rect width="100%" height="100%" fill="#fff"/><g fill="#000">${bars}</g></svg>`
}

export const DOSE_PRESETS = ['1-0-1', '1-1-1', '1-0-0', '0-0-1', '0-1-0', '1-1-1-1', 'SOS', 'As directed']
export const DOSE_NOTES = ['After food', 'Before food', 'Empty stomach', 'At bedtime', 'With milk', 'Apply locally']
