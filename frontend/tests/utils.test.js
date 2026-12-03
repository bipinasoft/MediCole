// Run: cd frontend && npm test   (uses Node's built-in test runner – no extra packages)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  amountInWords, billWhatsAppText, code128Svg, inr, parseExpiry, parseGS1, unitsDisplay, waLink, waNumber, fmtExpiry,
} from '../src/utils.js'

test('expiry typed on the counter becomes month end', () => {
  assert.equal(parseExpiry('11/27'), '2027-11-30')
  assert.equal(parseExpiry('11/2027'), '2027-11-30')
  assert.equal(parseExpiry('2027-11'), '2027-11-30')
  assert.equal(parseExpiry('1127'), '2027-11-30')
  assert.equal(parseExpiry('02/28'), '2028-02-29')
  assert.equal(parseExpiry('2027-11-15'), '2027-11-15')
  assert.equal(parseExpiry('13/27'), null)
  assert.equal(parseExpiry(''), null)
  assert.equal(fmtExpiry('2027-11-30'), '11/27')
})

test('GS1 DataMatrix / QR from medicine packs', () => {
  const p = parseGS1('(01)08901234500011(17)271130(10)AB123(21)SER9')
  assert.equal(p.gtin, '08901234500011')
  assert.equal(p.ean13, '8901234500011')
  assert.equal(p.batch, 'AB123')
  assert.equal(p.expiry, '2027-11-30')
  assert.equal(p.serial, 'SER9')
  const raw = parseGS1('0108901234500011172711001' + '0BATCH7\x1d21XYZ')
  assert.equal(raw.batch, 'BATCH7')
  assert.equal(raw.expiry, '2027-11-30') // day 00 = end of month
  assert.equal(parseGS1('8901234500011'), null)
})

test('strip + loose display', () => {
  assert.equal(unitsDisplay(25, 10, 'Strip'), '2 Strip + 5')
  assert.equal(unitsDisplay(20, 10, 'Strip'), '2 Strip')
  assert.equal(unitsDisplay(3, 1), '3')
})

test('Indian money format and amount in words', () => {
  assert.equal(inr(125000), '₹1,25,000.00')
  assert.equal(amountInWords(0), 'Rupees Zero Only')
  assert.equal(amountInWords(224), 'Rupees Two Hundred Twenty Four Only')
  assert.equal(amountInWords(125000), 'Rupees One Lakh Twenty Five Thousand Only')
  assert.equal(amountInWords(10000000), 'Rupees One Crore Only')
})

test('WhatsApp links use the Indian country code', () => {
  assert.equal(waNumber('98765 43210'), '919876543210')
  assert.equal(waNumber('+91 98765-43210'), '919876543210')
  assert.equal(waNumber('123'), '')
  assert.match(waLink('9876543210', 'Hi there'), /^https:\/\/wa\.me\/919876543210\?text=Hi%20there$/)
})

test('bill message for WhatsApp', () => {
  const sale = { bill_no: 'TP-W-2627-00001', bill_date: '2026-12-03T06:00:00', net_amount: 224, item_discount: 10,
    bill_discount: 0, loyalty_discount: 0, loyalty_earned_points: 2, public_url: 'https://x/#/bill/abc',
    items: [{ medicine_name: 'Dolo 650', qty_units: 15, units_per_pack: 15, amount: 33 }] }
  const t = billWhatsAppText(sale, { name: 'Shree Ganesh Medical', phone: '020-111' })
  assert.match(t, /Shree Ganesh Medical/)
  assert.match(t, /TP-W-2627-00001/)
  assert.match(t, /Total: ₹224.00/)
  assert.match(t, /You saved ₹10.00/)
  assert.match(t, /https:\/\/x\/#\/bill\/abc/)
})

test('Code-128 barcode: start B, checksum and stop', () => {
  const svg = code128Svg('2001000000013')
  assert.match(svg, /^<svg /)
  // bars = (start + 13 chars + checksum) * 3 bars + stop 4 bars
  assert.equal((svg.match(/<rect x=/g) || []).length, (1 + 13 + 1) * 3 + 4)
})
