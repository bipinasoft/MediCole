import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildBillHTML, buildDocHTML, buildDoseStickersHTML, buildLabelsHTML } from '../src/components/printBill.js'
import { code128Svg } from '../src/utils.js'

const shop = { name: 'Shree Ganesh Medical', address: 'Station Road', city: 'Pune', gstin: '27ABCDE1234F1Z5',
  drug_license_20: 'MH-20-1', drug_license_21: 'MH-21-1', pharmacist_name: 'Asha', pharmacist_reg_no: 'MSPC-1',
  bill_footer: 'Get well soon.', upi_id: 'shop@upi', logo_data: 'data:image/png;base64,AAAA' }
const sale = { bill_no: 'TP-W-2627-00007', bill_date: '2026-12-03T06:00:00', customer_name: 'Ravi', doctor_name: 'Dr Rao',
  payment_mode: 'CREDIT', gross_amount: 120, item_discount: 10, bill_discount: 0, loyalty_discount: 5, loyalty_redeemed_points: 5,
  taxable_amount: 100, cgst: 2.5, sgst: 2.5, round_off: 0, net_amount: 105, paid_amount: 50, user_name: 'Cashier',
  items: [{ medicine_name: 'Augmentin 625', schedule: 'H', batch_no: 'AG1', expiry_date: '2027-03-31', qty_units: 13,
    units_per_pack: 10, mrp: 120, amount: 110, gst_rate: 5, taxable_amount: 100, tax_amount: 5, hsn_code: '3004',
    dose: '1-0-1', dose_note: 'After food' }] }

for (const format of ['thermal', 'thermal58', 'a5', 'a4']) {
  test(`bill (${format}) carries shop logo, DL, GSTIN and totals`, () => {
    const html = buildBillHTML(sale, shop, format)
    for (const s of ['Shree Ganesh Medical', 'GSTIN: 27ABCDE1234F1Z5', 'MH-20-1 / MH-21-1', 'TP-W-2627-00007',
      'data:image/png;base64,AAAA', 'Rx-H', 'Balance due', 'shop@upi', 'Loyalty points (5)', 'Rupees One Hundred Five Only']) {
      assert.ok(html.includes(s), `${format} bill missing: ${s}`)
    }
    assert.ok(html.includes(format === 'a5' ? 'size: A5' : format === 'a4' ? 'size: A4' : format === 'thermal58' ? '58mm' : '80mm'))
  })
}

test('loose quantity on bill shows strips + loose', () => {
  assert.ok(buildBillHTML(sale, shop, 'thermal').includes('>1+3<'))
})

test('duplicate bill is marked', () => {
  assert.ok(buildBillHTML(sale, shop, 'a4', { duplicate: true }).includes('DUPLICATE TAX INVOICE'))
})

test('shop text is escaped', () => {
  const html = buildBillHTML({ ...sale, customer_name: '<script>x</script>' }, shop, 'a4')
  assert.ok(!html.includes('<script>x</script>') && html.includes('&lt;script&gt;'))
})

test('dose stickers show morning-noon-night', () => {
  const html = buildDoseStickersHTML(sale, shop, '50x25')
  assert.ok(html.includes('Augmentin 625') && html.includes('Morning') && html.includes('After food') && html.includes('size: 50mm 25mm'))
  assert.ok(buildDoseStickersHTML({ ...sale, items: [{ ...sale.items[0], dose: '', dose_note: '' }] }, shop).includes('No dose entered'))
})

test('barcode and shelf labels', () => {
  const labels = [{ name: 'Dolo 650', barcode: '8901234500011', mrp: 33, batch_no: 'B1', expiry: '11/27', rack: 'A1' }]
  const bar = buildLabelsHTML(labels, { type: 'barcode', size: '38x25', shop }, code128Svg)
  assert.ok(bar.includes('<svg') && bar.includes('8901234500011') && bar.includes('MRP ₹33.00'))
  const shelf = buildLabelsHTML(labels, { type: 'shelf', size: '65x38', shop }, code128Svg)
  assert.ok(shelf.includes('Rack A1') && shelf.includes('size: 65mm 38mm'))
})

test('debit note / purchase order document', () => {
  const html = buildDocHTML({ title: 'EXPIRY RETURN / DEBIT NOTE', shop, party: 'Shree Distributors', number: 'DN-W-2627-00001',
    date: '03/12/2026', columns: [{ key: 'name', label: 'Medicine' }, { key: 'amount', label: 'Amount', r: true }],
    rows: [{ name: 'Dolo', amount: 120 }], total: 120 })
  assert.ok(html.includes('DN-W-2627-00001') && html.includes('Shree Distributors') && html.includes('120.00'))
})
