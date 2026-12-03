# MediCole – test cases

There are two kinds of tests:

- **Automated:** 142 backend tests (pytest, using the real FastAPI app with a temporary database) and 17 frontend tests (Node's built-in test runner). They run with one command and on every push to GitHub.
- **Manual:** this checklist, for things a script can't check: printers, scanners, the camera, WhatsApp, the desktop app working offline, and the phone layout.

## How to run the automated tests

```bash
# Backend (from the repository root)
cd backend
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
pytest                      # all tests, about 1 minute
pytest tests/test_billing.py -k discount   # one area

# Frontend
cd frontend
npm test                    # node --test, no extra packages needed
```

Every backend test creates its own fresh shop (owner, pharmacist, cashier, stock keeper, accountant and a supplier), so the tests are independent and can run in any order.

## Automated coverage by feature

| Feature | Test file | What is checked |
|---|---|---|
| Login, roles, staff | `test_auth_staff.py` | Wrong password; login required; role defaults; tick-box custom permissions replace the role; owner cannot create another owner; duplicate username; short password; disabled user cannot log in; change password; set your own approval PIN but not your own permissions; many stores in one account (switching only to stores you were given); activity log records logins |
| Shops, plans | `test_shops.py` | Super admin onboards a shop with an owner and a sync key; GSTIN validation; name required; only the super admin lists shops; owner saves settings (regression for the 422 bug); owner cannot change plan or name; logo must be an image; print format A4/A5/80/58 mm; Free plan blocks GST reports (402); Basic plan allows GST but not loyalty; regenerate sync key |
| Medicines, catalogue | `test_medicines_catalog.py` | Search by name / salt / barcode; GTIN-14 matches EAN-13; unknown barcode; duplicate barcode; bad schedule or GST; default GST 5%; cannot delete a medicine that has stock; shops can't see each other's data; cashier can't see purchase rate; ready medicine list (H1 drugs marked, no duplicates); CSV import with opening stock and row errors; import template; shop barcodes are valid EAN-13 and scannable |
| Purchase entry | `test_purchase.py` | Stock and GST calculated with free qty; same batch adds up; expired batch rejected; short expiry warned; duplicate supplier invoice blocked; sale rate above MRP rejected; **margin ▲/▼ against the last purchase**; margin hidden without "view profit"; new medicine created from a bill row; **distributor CSV import** (header detection, matching, batch/expiry/free/PTR, previous PTR); photo import needs AI; purchase orders from the reorder list → sent → received through a purchase |
| Billing (GST) | `test_billing.py` | CGST/SGST split from MRP; bill numbering `PREFIX-DEVICE-FY-00001`; first-expiry-first-out across batches; loose tablet price; loose sale can be switched off; stock check and reduction; **expired batch blocked**, or an **alert (409) then billed with an audit entry** when the shop allows it; Schedule H (patient, doctor, "prescription seen"); cashier can't bill Rx; H1 needs doctor address and appears in the **H1 register**; Schedule X needs a prescription scan and appears in the X register; scan file stored and served; mandatory-scan setting; **discount within limit; above limit needs owner approval (password or PIN); pharmacist can't approve; bill discount counts toward the limit; no discount permission; per-person limit**; **bill date locked**, back-dating only within the allowed days (audited); credit (udhaar) with collection; payment mode check; customer and doctor remembered; **loyalty earn, minimum redeem, redeem, reverse on cancel, ledger, top list**; partial and full returns restock; cashier can't return; cancel restocks; **bill lock after N hours**; cancel needs permission; bill search; **public bill link** (no purchase rate or address leaked); cashier's bill hides purchase rate; dose and refill days saved |
| Stock and expiry | `test_stock_expiry.py` | Expired / sell first / expiring soon / good statuses and filter; staff can't see cost; **near-expiry list with party name and phone**; alert days follow shop settings; **expiry return to the supplier** (debit note number, amount at purchase rate, stock removed, credit note received, nothing left to return); write-off; adjustment rules and stock ledger; shortage list with suggested order; dashboard counts |
| Reports, GST, accounts | `test_reports_gst_accounts.py` | Day-wise sales totals with returns; **GSTR-1** B2B, B2CS net of credit notes, HSN with quantity, credit notes, document summary; **GSTR-1 Excel** (sheet names); **GSTR-3B** outward tax and ITC; **purchase register for GSTR-2B**; **tax by bill and by date**; GST needs permission (accountant allowed); **profit report** and profit hidden for staff; other reports load; **activity report filters**; **expense vouchers, supplier payment, day book by payment mode**, delete voucher, permission |
| Customers, orders, WhatsApp | `test_customers_orders_whatsapp.py` | Customer, doctor and supplier masters; **refill reminders** (due within 7 days); **online orders** from the public page (validation, prescription upload, accept, billing marks it READY); orders off or unknown shop; **WhatsApp share text** for collection, shortage, expiry and near-expiry by party; automatic sending without an API account is skipped and logged; **webhook provider**; **Meta template payload** (no new lines in parameters); **scheduler** sends due reports once a day |
| Offline sync | `test_sync.py` | Register a desktop (D1, D2…); bad key; pull returns shop, users and stock (without the sync key); cursors; **pushing an offline sale recomputes stock from the ledger** (a stale cached quantity can't win); pushing twice is safe; a device can't write into another shop; desktops can't push users; status and info endpoints |
| Bill reader | `test_importers.py` | CSV with title rows; semicolon CSV with separate CGST/SGST; Excel; expiry formats (11/27, Nov-27, 1127, 02/28…); pack size to units; text PDF lines and invoice header; PDF tables; unsupported files; photo without AI; name and barcode matching |
| Upgrades | `test_migrate.py` | An old database gets the new columns with defaults and keeps its data; running twice is safe |
| Frontend helpers | `frontend/tests/*.test.js` | Expiry typing; GS1 QR/DataMatrix; strip + loose display; ₹ format and amount in words (lakh/crore); WhatsApp numbers and links; bill WhatsApp text; Code-128 barcode; bill HTML in 80 mm / 58 mm / A5 / A4 with logo, DL, GSTIN, Rx mark, balance due, UPI, loyalty; duplicate bill; HTML escaping; dose stickers; barcode and shelf labels; debit note / purchase order document |

## Manual test checklist

Before a release, run these with the demo shop (`start-dev.bat`, log in as `owner1` / `Demo@123`). Tick each one, and write down the printer, scanner and phone models you used.

### Billing counter
| ID | Steps | Expected |
|---|---|---|
| M-01 | Scan a medicine barcode with a USB scanner in the New Bill search box | The medicine is added with the first-expiring batch; scanning again adds +1 |
| M-02 | Scan a GS1 QR / DataMatrix code from a pack (2D scanner) | The batch printed on the pack is picked |
| M-03 | On an Android phone in Chrome, tap 📷 and scan a barcode | The medicine is added |
| M-04 | Type a salt name (e.g. "paracetamol") | Brands with that salt appear; arrow keys and Enter pick one |
| M-05 | Sell 1 strip, then change to Loose and set 3 | The price updates; stock shows strips + loose |
| M-06 | Press F10 | The bill saves and the print dialog opens; F9 saves without printing; F8 clears |
| M-07 | Give a 20% discount as `cashier1` | A manager approval box appears; `owner1` with the password or PIN approves; the bill shows "approved by" |
| M-08 | Bill a Schedule H item as `cashier1` | Blocked; as `pharma1` it asks for the doctor and "prescription seen" |
| M-09 | Bill a Schedule X item | A prescription scan is required; the camera/file picker opens on a phone |
| M-10 | Enter a mobile number of a customer with loyalty points | The points show; redeeming reduces the bill |
| M-11 | After saving a bill with a mobile number, click **WhatsApp bill** | WhatsApp (desktop or phone) opens with the bill text and link |
| M-12 | Add a dose (1-0-1, After food) and click **Dose stickers** | Stickers print on the label printer at the chosen size |
| M-13 | Turn on POS mode in Settings | Full-screen billing; with silent print on, the desktop app prints straight to the default printer |

### Printing
| ID | Steps | Expected |
|---|---|---|
| P-01 | Settings → test print on an 80 mm thermal printer | Fits the width; logo, DL, GSTIN readable |
| P-02 | Same on a 58 mm printer (bill size 58 mm) | Nothing cut off |
| P-03 | A4 and A5 bills | Table with HSN, batch, expiry and GST; signature area |
| P-04 | Labels → print barcode labels on a 38×25 mm label printer, then scan them | They scan and open the right medicine |
| P-05 | Shelf labels 65×38 mm | Name, MRP and rack readable from 1 m |

### Stock, expiry and purchase
| ID | Steps | Expected |
|---|---|---|
| S-01 | Purchase → upload a distributor CSV / Excel / PDF bill | The rows fill in; new medicines are marked yellow; ▲/▼ margin shows; save adds stock |
| S-02 | Upload a photo of a bill (with `ANTHROPIC_API_KEY` set) | The rows fill in; check every row before saving |
| S-03 | Expiry & Returns → party-wise → select batches → Send for expiry return | A debit note prints; stock is removed; "WhatsApp party" opens a message to the supplier |
| S-04 | Purchase Orders → Create & WhatsApp → Receive stock | WhatsApp opens with the order; receiving pre-fills Stock In |
| S-05 | Medicines → Ready medicine list → Add selected | The medicines are added with schedule and 5% GST |

### Staff control and accounts
| ID | Steps | Expected |
|---|---|---|
| A-01 | Staff → untick "See profit & purchase rates" for a pharmacist | The pharmacist no longer sees purchase rates, margins or the profit report |
| A-02 | Settings → bill lock 0 hours; try to cancel yesterday's bill | Blocked: "Use Return instead" |
| A-03 | Reports → Activity report → filter "DISCOUNT APPROVED" | Shows who approved which bill |
| A-04 | GST Returns → GSTR-1 → Excel for CA | The Excel opens with b2b, b2cs, hsn, credit_notes and docs sheets |
| A-05 | Expenses → add Rent and Pay supplier; open the Day book | The totals by mode are correct |

### WhatsApp automatic messages (needs a WhatsApp Business API account)
| ID | Steps | Expected |
|---|---|---|
| W-01 | Set `WA_*` in `backend/.env` and the owner's number in Settings; click **Send now (API)** | The message arrives; the log shows SENT |
| W-02 | Leave it running overnight | The collection list arrives at 9:30 pm and the shortage list the next morning; each is sent only once |

### Online orders
| ID | Steps | Expected |
|---|---|---|
| O-01 | Turn on online orders; open `http://<PC-IP>:5173/#/shop/<CODE>` on a phone | The order form shows the shop logo; an order with a prescription photo is received |
| O-02 | Online Orders → Accept → Make bill | WhatsApp opens to the customer; billing is pre-filled; the order becomes READY |

### Desktop app and offline sync
| ID | Steps | Expected |
|---|---|---|
| D-01 | Install the desktop app; Connect to my shop with the Desktop key | The shop, users and stock download; you can log in |
| D-02 | Unplug the internet; make 5 bills and a stock entry | Works; the top badge shows "Offline" or "N to sync" |
| D-03 | Reconnect | Sync runs within 5 minutes (or on click); the bills appear on the web; stock matches on both |
| D-04 | Bill the same batch on the web and on the desktop while offline, then sync | Stock = purchase − both sales (never wrong) |
| D-05 | File → Backup data… | A `.db` file is saved; the daily backups folder has today's file |
| D-06 | Switch the power off during billing, then reopen | Saved bills are still there |

### Phone and tablet layout
| ID | Steps | Expected |
|---|---|---|
| R-01 | Open on a 375 px phone | The ☰ menu works; bill lines show as cards; Save & Print is reachable |
| R-02 | Install to the home screen (Chrome → Add to Home screen) | The MediCole icon appears; it opens full screen |
