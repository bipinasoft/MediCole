// Builds a GST tax invoice for the shop and prints it (80mm thermal or A4).
// The header (shop name, address, GSTIN, drug licence numbers, pharmacist) comes from the
// shop profile, so each onboarded shop prints its own bill.
import { amountInWords, fmtDateTime, fmtExpiry } from '../utils.js'

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
const r2 = (n) => Number(n || 0).toFixed(2)

function taxSummary(items) {
  const by = {}
  items.forEach(i => {
    const k = i.gst_rate || 0
    by[k] = by[k] || { taxable: 0, tax: 0 }
    by[k].taxable += i.taxable_amount
    by[k].tax += i.tax_amount
  })
  return Object.entries(by).sort((a, b) => a[0] - b[0])
}

export function buildBillHTML(sale, shop, format = 'thermal', opts = {}) {
  const thermal = format === 'thermal' || format === 'thermal58'
  const narrow = format === 'thermal58'
  const items = sale.items || []
  const rx = items.some(i => ['H', 'H1', 'X', 'NDPS'].includes(i.schedule))
  const qtyTxt = (i) => {
    const upp = Math.max(i.units_per_pack || 1, 1)
    if (upp === 1) return i.qty_units
    const packs = Math.floor(i.qty_units / upp), loose = i.qty_units % upp
    return packs ? `${packs}${loose ? '+' + loose : ''}` : `${loose} loose`
  }
  const head = `
    <div class="c">${shop.logo_data ? `<img class="logo" src="${shop.logo_data}" alt="">` : ''}<div class="shop">${esc(shop.name)}</div>
    <div>${esc([shop.address, shop.city, shop.pincode].filter(Boolean).join(', '))}</div>
    ${shop.phone ? `<div>Ph: ${esc(shop.phone)}</div>` : ''}
    ${shop.gstin ? `<div>GSTIN: ${esc(shop.gstin)}</div>` : ''}
    ${shop.drug_license_20 || shop.drug_license_21 ? `<div>D.L. No: ${esc([shop.drug_license_20, shop.drug_license_21].filter(Boolean).join(' / '))}</div>` : ''}
    ${shop.fssai_no ? `<div>FSSAI: ${esc(shop.fssai_no)}</div>` : ''}
    <div class="title">${opts.duplicate ? 'DUPLICATE ' : ''}TAX INVOICE${sale.status === 'CANCELLED' ? ' (CANCELLED)' : ''}</div></div>
    <table class="meta"><tr><td>Bill: <b>${esc(sale.bill_no)}</b></td><td class="r">${fmtDateTime(sale.bill_date)}</td></tr>
    ${sale.customer_name ? `<tr><td colspan="2">Patient: ${esc(sale.customer_name)}${sale.customer_phone ? ' · ' + esc(sale.customer_phone) : ''}</td></tr>` : ''}
    ${sale.customer_gstin ? `<tr><td colspan="2">Cust. GSTIN: ${esc(sale.customer_gstin)}</td></tr>` : ''}
    ${sale.doctor_name ? `<tr><td colspan="2">Dr.: ${esc(sale.doctor_name)}${sale.doctor_reg_no ? ' (Reg ' + esc(sale.doctor_reg_no) + ')' : ''}</td></tr>` : ''}
    </table>`

  const rows = thermal
    ? items.map((i, n) => `
      <tr><td colspan="4"><b>${n + 1}. ${esc(i.medicine_name)}</b>${['H', 'H1', 'X', 'NDPS'].includes(i.schedule) ? ' <span class="rx">Rx-' + i.schedule + '</span>' : ''}</td></tr>
      <tr class="sub"><td>B:${esc(i.batch_no)} E:${fmtExpiry(i.expiry_date)}</td><td class="r">${qtyTxt(i)}</td><td class="r">${r2(i.mrp)}</td><td class="r">${r2(i.amount)}</td></tr>`).join('')
    : items.map((i, n) => `
      <tr><td>${n + 1}</td><td>${esc(i.medicine_name)}${['H', 'H1', 'X', 'NDPS'].includes(i.schedule) ? ' <span class="rx">Rx-' + i.schedule + '</span>' : ''}<br><small>${esc(i.manufacturer || '')}</small></td>
      <td>${esc(i.hsn_code || '')}</td><td>${esc(i.batch_no)}</td><td>${fmtExpiry(i.expiry_date)}</td><td class="r">${qtyTxt(i)}</td>
      <td class="r">${r2(i.mrp)}</td><td class="r">${i.discount_pct ? r2(i.discount_pct) + '%' : ''}</td><td class="r">${i.gst_rate}%</td><td class="r">${r2(i.amount)}</td></tr>`).join('')

  const table = thermal
    ? `<table class="items"><tr class="h"><th>Item</th><th class="r">Qty</th><th class="r">MRP</th><th class="r">Amt</th></tr>${rows}</table>`
    : `<table class="items a4"><tr class="h"><th>#</th><th>Medicine</th><th>HSN</th><th>Batch</th><th>Exp</th><th class="r">Qty</th><th class="r">MRP</th><th class="r">Disc</th><th class="r">GST</th><th class="r">Amount</th></tr>${rows}</table>`

  const tax = taxSummary(items).map(([rate, v]) =>
    `<tr><td>GST ${rate}%</td><td class="r">${r2(v.taxable)}</td><td class="r">${r2(v.tax / 2)}</td><td class="r">${r2(v.tax / 2)}</td></tr>`).join('')
  const saved = (sale.item_discount || 0) + (sale.bill_discount || 0) + (sale.loyalty_discount || 0)
  const due = (sale.net_amount || 0) - (sale.paid_amount || 0)

  const totals = `
    <table class="tot">
      <tr><td>Total MRP</td><td class="r">${r2(sale.gross_amount)}</td></tr>
      ${saved - (sale.loyalty_discount || 0) > 0.009 ? `<tr><td>Discount</td><td class="r">- ${r2(saved - (sale.loyalty_discount || 0))}</td></tr>` : ''}
      ${(sale.loyalty_discount || 0) > 0.009 ? `<tr><td>Loyalty points (${sale.loyalty_redeemed_points})</td><td class="r">- ${r2(sale.loyalty_discount)}</td></tr>` : ''}
      <tr><td>Taxable value</td><td class="r">${r2(sale.taxable_amount)}</td></tr>
      <tr><td>CGST + SGST</td><td class="r">${r2((sale.cgst || 0) + (sale.sgst || 0))}</td></tr>
      ${Math.abs(sale.round_off || 0) > 0.001 ? `<tr><td>Round off</td><td class="r">${r2(sale.round_off)}</td></tr>` : ''}
      <tr class="net"><td>NET AMOUNT</td><td class="r">₹ ${r2(sale.net_amount)}</td></tr>
      <tr><td>Paid (${esc(sale.payment_mode)})</td><td class="r">${r2(sale.paid_amount)}</td></tr>
      ${due > 0.009 ? `<tr><td><b>Balance due</b></td><td class="r"><b>${r2(due)}</b></td></tr>` : ''}
    </table>
    <div class="words">${amountInWords(sale.net_amount)}</div>
    ${saved > 0.009 ? `<div class="c save">You saved ₹ ${r2(saved)}</div>` : ''}
    <table class="taxs"><tr class="h"><th>Tax</th><th class="r">Taxable</th><th class="r">CGST</th><th class="r">SGST</th></tr>${tax}</table>`

  const foot = `
    ${rx ? `<div class="note">Rx medicines dispensed against prescription of a Registered Medical Practitioner.</div>` : ''}
    <div class="sign"><div>Pharmacist: ${esc(sale.pharmacist_name || shop.pharmacist_name || '')}${shop.pharmacist_reg_no ? ' (Reg ' + esc(shop.pharmacist_reg_no) + ')' : ''}</div>
    ${thermal ? '' : '<div class="r">Authorised Signatory<br><br>For ' + esc(shop.name) + '</div>'}</div>
    ${sale.loyalty_earned_points > 0 ? `<div class="c">Loyalty points earned: <b>${sale.loyalty_earned_points}</b></div>` : ''}
    ${shop.upi_id && (sale.net_amount - sale.paid_amount) > 0.009 ? `<div class="c">Pay by UPI: <b>${esc(shop.upi_id)}</b></div>` : ''}
    ${sale.public_url ? `<div class="c tiny">Bill online: ${esc(sale.public_url)}</div>` : ''}
    <div class="c foot">${esc(shop.bill_footer || '')}</div>
    <div class="c tiny">Billed by ${esc(sale.user_name || '')} · MediCole</div>`

  const a5 = format === 'a5'
  const css = thermal ? `
    @page { size: ${narrow ? '58mm' : '80mm'} auto; margin: 2mm; }
    body { width: ${narrow ? '54mm' : '76mm'}; font-family: 'Fira Mono', Consolas, 'Courier New', monospace; font-size: ${narrow ? '9.5px' : '11px'}; color:#000; margin:0 }
    .logo { max-width: 40mm; max-height: 18mm }
    .shop { font-size: 15px; font-weight: bold } .title{ margin-top:4px; font-weight:bold; border-top:1px dashed #000; border-bottom:1px dashed #000; padding:2px 0 }
    table { width: 100%; border-collapse: collapse } .items .h th { border-bottom: 1px dashed #000; text-align:left }
    .sub td { font-size: 10px; padding-bottom: 3px } .tot { border-top: 1px dashed #000; margin-top: 4px }
    .net td { font-size: 14px; font-weight: bold; border-top: 1px dashed #000; border-bottom: 1px dashed #000 }
    .taxs { font-size: 10px; margin-top: 4px } .taxs .h th{ border-bottom:1px dashed #000; text-align:left }
  ` : `
    @page { size: ${a5 ? 'A5' : 'A4'}; margin: ${a5 ? '7mm' : '12mm'}; }
    body { font-family: 'Fira Sans', 'Segoe UI', Arial, sans-serif; font-size: ${a5 ? '10px' : '12px'}; color:#000 }
    .logo { max-height: 22mm; max-width: 60mm }
    .shop { font-size: 22px; font-weight: bold } .title { margin: 8px 0; font-size: 14px; font-weight: bold; letter-spacing: 2px }
    table { width: 100%; border-collapse: collapse } .meta td { padding: 2px 0 }
    .items { margin-top: 8px } .items th, .items td { border: 1px solid #999; padding: 4px } .items .h th { background: #eee; text-align:left }
    .tot { width: 45%; margin-left: auto; margin-top: 8px } .tot td { padding: 2px 4px }
    .net td { font-size: 15px; font-weight: bold; border-top: 2px solid #000 }
    .taxs { width: 60%; margin-top: 8px } .taxs th, .taxs td { border: 1px solid #ccc; padding: 3px }
    .sign { display:flex; justify-content: space-between; margin-top: 24px }
  `
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(sale.bill_no)}</title><style>
    ${css}
    .c{text-align:center} .r{text-align:right} .rx{border:1px solid #000; padding:0 2px; font-size:9px}
    .words{ font-style: italic; margin: 4px 0 } .note{ font-size:10px; margin-top:6px } .foot{ margin-top:6px }
    .tiny{ font-size:9px; color:#444 } .save{ font-weight:bold; margin:3px 0 }
  </style></head><body>${head}${table}${totals}${foot}</body></html>`
}

export function printHTML(html, { silent = false } = {}) {
  // Desktop app: print through Electron (supports silent printing to the default thermal printer)
  if (window.rnDesktop?.printHTML) {
    window.rnDesktop.printHTML(html, { silent })
    return
  }
  const iframe = document.createElement('iframe')
  iframe.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0'
  document.body.appendChild(iframe)
  const doc = iframe.contentWindow.document
  doc.open(); doc.write(html); doc.close()
  setTimeout(() => {
    iframe.contentWindow.focus()
    iframe.contentWindow.print()
    setTimeout(() => iframe.remove(), 2000)
  }, 250)
}

export function printBill(sale, shop, opts = {}) {
  const format = opts.format || localStorage.getItem('rn_print_format') || shop.print_format || 'thermal'
  printHTML(buildBillHTML(sale, shop, format, opts), { silent: opts.silent ?? localStorage.getItem('rn_silent_print') === '1' })
}


// ---------- dose stickers (small labels stuck on each medicine for the patient)
export function buildDoseStickersHTML(sale, shop, size = '50x25') {
  const items = (sale.items || []).filter(i => i.dose || i.dose_note)
  const [w, h] = size.split('x').map(Number)
  const parts = (d) => {
    const p = (d || '').split('-')
    return p.length >= 3 && p.every(x => /^\d+(\.\d+)?$/.test(x)) ? p : null
  }
  const stickers = items.map(i => {
    const p = parts(i.dose)
    const doseHtml = p
      ? `<table class="d"><tr>${['Morning', 'Noon', 'Night', 'Late'].slice(0, p.length).map(x => `<td>${x}</td>`).join('')}</tr>
         <tr>${p.map(x => `<td><b>${esc(x)}</b></td>`).join('')}</tr></table>`
      : `<div class="big">${esc(i.dose || '')}</div>`
    return `<div class="st"><div class="m">${esc(i.medicine_name)}</div>${doseHtml}
      <div class="n">${esc(i.dose_note || '')}</div>
      <div class="f">${esc(sale.customer_name || '')} · ${esc(shop.name)} · ${fmtDateTime(sale.bill_date).slice(0, 10)}</div></div>`
  }).join('')
  return `<!doctype html><html><head><meta charset="utf-8"><title>Dose stickers</title><style>
    @page { size: ${w}mm ${h}mm; margin: 0 }
    body { margin: 0; font-family: Arial, sans-serif }
    .st { width: ${w}mm; height: ${h}mm; box-sizing: border-box; padding: 1.5mm 2mm; page-break-after: always; overflow: hidden }
    .m { font-weight: bold; font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
    .d { width: 100%; border-collapse: collapse; font-size: 8px; text-align: center; margin: 1px 0 } .d td { border: 1px solid #000; padding: 0 }
    .d b { font-size: 11px } .big { font-size: 13px; font-weight: bold; text-align: center }
    .n { font-size: 9px; text-align: center } .f { font-size: 7px; color: #333; text-align: center; white-space: nowrap; overflow: hidden }
  </style></head><body>${stickers || '<p>No dose entered on this bill.</p>'}</body></html>`
}

// ---------- barcode / shelf labels
export function buildLabelsHTML(labels, { type = 'barcode', size = '38x25', shop = {} } = {}, code128Svg) {
  const [w, h] = size.split('x').map(Number)
  const html = labels.map(l => {
    if (type === 'shelf') {
      return `<div class="lb shelf"><div class="nm">${esc(l.name)}</div><div class="gn">${esc(l.generic_name || '')}</div>
        <div class="row"><span>MRP ₹${r2(l.mrp)}</span><span>${esc(l.rack ? 'Rack ' + l.rack : '')}</span></div>
        ${l.barcode ? `<div class="bc">${code128Svg(l.barcode, { height: 18, module: 1 })}</div>` : ''}</div>`
    }
    return `<div class="lb"><div class="nm">${esc(l.name)}</div>
      <div class="bc">${code128Svg(l.barcode || '', { height: 30, module: 1.1 })}</div>
      <div class="code">${esc(l.barcode || '')}</div>
      <div class="row"><span>${l.mrp ? 'MRP ₹' + r2(l.mrp) : ''}</span><span>${esc(l.batch_no ? 'B:' + l.batch_no : '')}${l.expiry ? ' E:' + esc(l.expiry) : ''}</span></div></div>`
  }).join('')
  return `<!doctype html><html><head><meta charset="utf-8"><title>Labels</title><style>
    @page { size: ${w}mm ${h}mm; margin: 0 }
    body { margin: 0; font-family: Arial, sans-serif }
    .lb { width: ${w}mm; height: ${h}mm; box-sizing: border-box; padding: 1mm 1.5mm; page-break-after: always; overflow: hidden; text-align: center }
    .nm { font-weight: bold; font-size: ${type === 'shelf' ? 12 : 8}px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
    .gn { font-size: 8px; color: #333; white-space: nowrap; overflow: hidden }
    .bc svg { max-width: 100%; height: auto } .code { font-size: 7px; letter-spacing: 1px }
    .row { display: flex; justify-content: space-between; font-size: ${type === 'shelf' ? 11 : 7}px; font-weight: bold }
  </style></head><body>${html}</body></html>`
}

// ---------- simple A4 documents (debit note to supplier, purchase order)
export function buildDocHTML({ title, shop, party, number, date, columns, rows, totalLabel, total, note }) {
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(title)} ${esc(number || '')}</title><style>
    @page { size: A4; margin: 12mm } body { font-family: Arial, sans-serif; font-size: 12px }
    .hd { display:flex; justify-content: space-between; border-bottom: 2px solid #000; padding-bottom: 6px }
    .shop { font-size: 20px; font-weight: bold } h2 { text-align: center; letter-spacing: 2px; margin: 10px 0 }
    table { width: 100%; border-collapse: collapse; margin-top: 10px } th, td { border: 1px solid #999; padding: 4px; text-align: left }
    th { background: #eee } .r { text-align: right } .logo { max-height: 18mm }
  </style></head><body>
    <div class="hd"><div>${shop.logo_data ? `<img class="logo" src="${shop.logo_data}"><br>` : ''}<span class="shop">${esc(shop.name)}</span><br>
      ${esc([shop.address, shop.city].filter(Boolean).join(', '))}<br>${shop.gstin ? 'GSTIN: ' + esc(shop.gstin) + '<br>' : ''}
      ${shop.drug_license_20 ? 'DL: ' + esc([shop.drug_license_20, shop.drug_license_21].filter(Boolean).join(' / ')) : ''}</div>
      <div class="r">No: <b>${esc(number || '')}</b><br>Date: ${esc(date || '')}</div></div>
    <h2>${esc(title)}</h2>
    <div>To: <b>${esc(party || '')}</b></div>
    <table><tr>${columns.map(c => `<th class="${c.r ? 'r' : ''}">${esc(c.label)}</th>`).join('')}</tr>
      ${rows.map(r => `<tr>${columns.map(c => `<td class="${c.r ? 'r' : ''}">${esc(r[c.key] ?? '')}</td>`).join('')}</tr>`).join('')}
      ${total !== undefined ? `<tr><td colspan="${columns.length - 1}" class="r"><b>${esc(totalLabel || 'Total')}</b></td><td class="r"><b>${r2(total)}</b></td></tr>` : ''}
    </table>
    ${note ? `<p>${esc(note)}</p>` : ''}
    <p style="margin-top:40px; text-align:right">For ${esc(shop.name)}<br><br>Authorised signatory</p>
  </body></html>`
}
