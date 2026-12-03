# MediCole – detailed features and design notes

One application for Indian medical stores that runs **in the browser (web)** and as a **Windows desktop app that keeps working without internet**. Built with **React + FastAPI**. The web/central server uses **PostgreSQL** and each desktop uses **SQLite**.

It is made for counter staff who know billing but are not technical: big buttons, a scan-first billing screen, keyboard shortcuts and plain-English messages.

---

## 1. Features

### Billing / POS
- **Scan to bill.** Any USB or Bluetooth barcode scanner in keyboard mode works. 2D scanners can also read **GS1 DataMatrix / QR** codes, and the batch number and expiry are picked up automatically.
- Search by brand name, composition (generic) or barcode, with type-ahead.
- **FEFO (first-expiry-first-out)**: billing picks the batch that expires first. Batches that expire soon are highlighted in orange with a "sell first" message.
- **Expired stock can never be billed**. A shop setting controls this and it is ON by default.
- **Strip or loose sale**: you can sell cut strips, and stock is kept in units.
- Item discount, extra bill discount, MRP-inclusive GST split into CGST and SGST, and rounding to the nearest rupee.
- Payment by Cash (with change calculation), UPI, Card, or **Credit (udhaar)** with a dues ledger and collection.
- **POS mode**: a full-screen billing screen with large fonts, silent printing to a thermal printer, and the shortcuts below.
  - F10 Save & Print · F9 Save · F8 Clear · F7 Prescription · Alt+1..4 payment mode
  - F2 Billing · F3 Stock In · F4 Stock · F6 Expiry
- Customers and doctors are remembered by mobile number and name for the next visit.
- Bill history, reprint (marked "DUPLICATE"), partial or full **returns**, and same-day **cancellation**. Returned or cancelled items go back into stock.

### Prescription compliance (Drugs & Cosmetics Rules 1945, Rule 65 / CDSCO / PCI)
| Schedule | What the software enforces |
|---|---|
| OTC / G | Nothing extra. |
| **H** | Patient name and doctor name are required. The pharmacist must tick "Prescription seen" or attach a scan. A shop setting can make the scan mandatory. |
| **H1** | Same as H, plus the doctor's address or registration number. The **Schedule H1 register** is generated automatically (prescriber name and address, patient, drug, quantity). It must be kept for **3 years**. |
| **X / NDPS** | A prescription **scan is mandatory** (the copy must be kept for **2 years**). A separate register is generated. |
| All Rx | Only users with the *Sell Rx medicines* permission can bill these (Pharmacist or Owner), in line with Rule 65(2), dispensing under a registered pharmacist. The pharmacist's name and registration number are printed on the bill. |

You can take prescription scans with a webcam or phone camera, or upload them as an image or PDF. They are stored with the bill and sync with it.

> The schedule of each medicine is set in the Medicine master. Always confirm it from the pack label (the "Rx" or "Schedule H/H1/X" warning) and the latest CDSCO notifications. The software enforces the rule you set; it does not decide the legal category for you.

### Stock
- **Stock In by scanning**: scan each pack, and the batch and expiry fill in from GS1 codes. Scanning the same pack again adds +1. If a medicine is new, a quick "Add medicine" form opens with the barcode already filled in.
- Supplier invoices: you can enter free quantity, discount, GST and MRP. Duplicate invoice numbers are blocked.
- Opening-stock entry for shops moving from paper or another software.
- **Balance stock**: shown batch-wise, with value at MRP and at cost, and a CSV/Excel export.
- **Low stock / reorder list** with a suggested order quantity.
- Stock adjustments for count corrections, damage, expiry write-off, and returns to the supplier. Every change is recorded in a stock ledger.

### Expiry management
- Three alert levels, which you can configure per shop:
  - **Expired**: remove from the shelf.
  - **Sell first**: 30 days by default.
  - **Expiring soon**: 90 days by default.
- The dashboard shows a "Sell these first" list, with rack locations, so staff can suggest these batches to customers.
- Expired batches can be removed in bulk as "Returned to supplier" or "Written off".
- Stock-in warns you if you receive a batch with a short expiry, and blocks a batch that has already expired.

### Reports
Available reports:
- Day-wise sales (cash, UPI, card and credit split)
- GST summary, rate-wise and HSN-wise, plus input GST on purchases (helps with GSTR-1 and GSTR-3B)
- H1 register, X/NDPS register and all Rx sales
- Top-selling medicines
- Stock valuation
- Activity (audit) log

Every report can be exported to CSV/Excel or printed.

### Multi-shop, Super Admin and roles
- The **Super Admin** onboards any number of shops. Each shop has its own name, address, GSTIN, drug licence numbers (Form 20/21, Form 20F), pharmacist and bill prefix, and creates its first owner login.
- Every record carries its `shop_id`, so each shop sees **only its own data**. The Super Admin can open any shop.
- **Each printed bill uses that shop's own name and details.** Thermal 80 mm and A4 formats are available.
- Roles and permissions:

| Role | Can do |
|---|---|
| Super Admin | Everything, across all shops; onboards shops; creates any user |
| Shop Owner / Admin | Everything in their own shop; creates users; changes shop settings |
| Pharmacist | Billing including Rx medicines, returns, stock-in, medicines, reports |
| Billing Operator | Billing (OTC only), view stock |
| Stock Keeper | Stock-in, adjustments, medicines, suppliers |
| Accountant | Reports, view stock |

### Offline desktop and sync
- The desktop app runs the same FastAPI server on `127.0.0.1` with a local SQLite file. Billing, stock and reports all work **without internet**.
- SQLite runs in WAL mode with `synchronous=FULL`, so data is not lost if the power goes off. The app also makes an **automatic daily backup** (the last 14 are kept) and has a manual *File → Backup data…* option.
- When the computer is online, it syncs automatically every 5 minutes. You can also click the sync badge in the top bar.

**How sync stays correct**
- Every record has a UUID, so records created on different computers never clash.
- Stock is an **append-only ledger** of movements. Batch quantities are recalculated from this ledger after every sync. Two counters selling the same batch while offline therefore cannot corrupt stock.
- Bill numbers include a device code (`RNM-D1-2627-00012` from desktop 1, `RNM-W-…` from the web), so numbers never collide. They restart every Indian financial year.
- Master data such as medicines and customers uses last-write-wins. The shop profile and users are managed online and flow down to the desktops.

---

## 1b. Feature checklist (v2)

| Area | What is included | Where |
|---|---|---|
| **GST billing** | Search by name / salt / barcode, strip or loose with auto price, A4 / A5 / 80 mm / 58 mm printing, **shop logo + DL + GSTIN on every bill**, UPI ID on bill | New Bill, Settings |
| **Bill on WhatsApp** | One-tap "WhatsApp bill" (works with no setup); optional automatic sending via WhatsApp Business API; public bill link (view / PDF) | New Bill, Bills |
| **Stock & expiry** | Batch-wise stock with expiry; alert / block when an expired batch is billed; **near-expiry list party-wise** with one-click **expiry return (debit note)** to the supplier | Balance Stock, Expiry & Returns |
| **WhatsApp lists** | Shortage list daily, expiry list monthly, near-expiry with party weekly, day collection every night (automatic with API, or "Share on WhatsApp" button) | Settings → WhatsApp reports |
| **Purchase entry** | **Upload distributor bill** – CSV / Excel / PDF (and photo with AI key). Batch, expiry, MRP, PTR, scheme (free qty), GST filled in; **margin ▲/▼ vs last purchase**; bill total & GST | Purchase / Stock In |
| **GST & accounts** | **GSTR-1** (B2B, B2CS, HSN, credit notes, docs), **GSTR-3B** summary, purchase register for **GSTR-2B** matching, tax by bill / by date – **Excel for CA** (Basic plan +) | GST Returns |
| **Staff control** | Own login per staff, tick-box permissions, **hide profit**, **stop discount changes / discount limit + manager PIN approval**, **bill date locked**, bill lock (cancel only within N hours), activity report, nightly collection on WhatsApp | Staff, Settings, Reports |
| **Also included** | Ready medicine list (78 common medicines), H1 & X registers, **barcode & shelf labels** (Code-128, shop barcodes), **dose stickers**, **refill reminders**, **loyalty points**, **online orders** (public order page + prescription upload), **many stores in one account** (owner store switcher) | Medicines, Labels, Customers, Online Orders |
| **More** | Purchase orders from reorder list (WhatsApp to supplier → receive into stock), expense tracking & vouchers, day book, profit report, CSV/Excel import of medicines & opening stock, camera barcode scanning on phones, mobile layout | Purchase Orders, Expenses / Accounts |

**Plans** (set per shop by Super Admin): *Free* – billing, stock, expiry, basic reports, labels, WhatsApp share. *Basic* – + GST reports, bill import, staff control, purchase orders, accounts, automatic WhatsApp. *Pro* – + AI photo bill reading, loyalty, refill reminders, online orders, multi-store.

**GST rates:** from 22-Sep-2025 most medicines are 5% (36 life-saving drugs nil). The default for new medicines is 5%; check old items still at 12%.

**WhatsApp automatic messages** need a WhatsApp Business API account (Meta Cloud API or an Indian BSP via webhook) and approved *utility* templates – see `backend/.env.example`. Without it, every list and bill has a **Share on WhatsApp** button that opens WhatsApp with the message ready.

**Bill photo reading** needs `ANTHROPIC_API_KEY` in `backend/.env`. CSV, Excel and normal PDF bills work without it. Always review the rows before saving.

---

## 2. Project structure
```
rn-medical-store/
├── backend/            FastAPI app (server + desktop modes)
│   ├── app/
│   │   ├── models.py   all tables (UUID ids, shop_id, sync fields)
│   │   ├── security.py roles, permissions, password hashing, JWT
│   │   ├── hooks.py    stamps sync metadata on every save
│   │   └── routers/    auth, shops, users, medicines, parties, stock, billing, reports, sync, system
│   ├── run_server.py   entry point (also used by the desktop build)
│   └── .env.example
├── frontend/           React (Vite) UI – same build for web and desktop
├── desktop/            Electron shell (starts local server, printing, backups)
├── Dockerfile, docker-compose.yml   web/central server with PostgreSQL
├── start-dev.bat       one-click trial on Windows
└── build-desktop.bat   builds the Windows installer
```

---

## 3. Try it on your PC (Windows)
Requirements: **Python 3.10+** and **Node.js 18+**. The backend restarts by itself when code changes (`--reload`). Phones on the same Wi-Fi can open `http://<PC-IP>:5173`.

1. Double-click **`start-dev.bat`**. It installs everything, creates a demo shop, and opens http://localhost:5173.
2. Log in with one of these accounts:
   - `superadmin` / `Admin@123`: Super Admin. Change this password straight away.
   - `owner1`, `pharma1`, `cashier1` or `stock1`, all with password `Demo@123`: users of the demo shop. The demo includes expired and near-expiry batches.

Manual steps (any OS):
```bash
cd backend
python -m venv .venv && .venv/Scripts/activate      # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m app.seed_demo        # optional demo data
python run_server.py 8000      # API docs at http://localhost:8000/docs

cd ../frontend
npm install
npm run dev                    # http://localhost:5173
```

## 4. Put the web version online (central server)
```bash
# edit passwords/secrets in docker-compose.yml first
docker compose up -d --build
```
Open `http://SERVER:8000` and log in as superadmin. Put the server behind **HTTPS** (Nginx, Caddy or a cloud load balancer) before shops start using it. Desktop sync sends data to this server.

## 5. Desktop app for a shop
1. On a Windows build PC, run **`build-desktop.bat`**. This creates `desktop\release\RN Medical Store Setup 1.0.0.exe`.
2. Install it on the shop computer.
3. On the central web app, the Super Admin goes to **All Shops → Desktop key**. Copy the server address, shop code and sync key.
4. When the app opens for the first time, choose **Connect to my shop** and enter those three details. This needs internet once. It downloads the shop profile, users, medicines and stock.
5. From then on, the app works offline and syncs automatically.

Shops that will never use the web version can choose **"Use without internet"** for a standalone setup.

## 6. Hardware
- **Barcode scanner:** use any USB or Bluetooth scanner in "keyboard / HID" mode, with the suffix set to Enter. A 2D scanner is recommended because it also reads QR and DataMatrix codes.
- **Printer:** any 80 mm thermal printer (Epson TM-T82, TVS RP3160, etc.) set as the Windows default, or any A4 printer. Turn on *Settings → Print directly without asking* for one-click POS printing in the desktop app.
- **Prescription scan:** webcam, phone camera (the web version on mobile opens the camera), or a flatbed scanner (upload the image or PDF).

---

## 7. What was added beyond the original brief
- FEFO batch picking and a hard block on selling expired stock.
- Loose or strip sale, with stock kept in units.
- GS1 DataMatrix/QR parsing for faster, error-free stock entry.
- Auto-generated H1 and X registers, and a pharmacist-only rule for Rx billing.
- Drug licence numbers, GSTIN and pharmacist registration printed on the invoice; amount in words; "You saved ₹…".
- Credit (udhaar) ledger and collections; customer and doctor memory.
- Returns and cancellation that put stock back; duplicate-invoice protection on purchases.
- GST rate/HSN report and input-tax summary.
- An audit log of every login, bill, return, stock change and settings change.
- Automatic daily backups on desktop, plus manual backup.
- Indian financial-year bill numbering, and IST-based day reports.

## 8. Before going live (checklist)
- [ ] Change `SECRET_KEY`, the database password and the super admin password.
- [ ] Turn on HTTPS for the central server, and back up PostgreSQL daily.
- [ ] Use **Alembic** migrations for future database changes (tables are currently created automatically on first start).
- [ ] Enter correct schedules (H/H1/X) and GST rates for your medicine master. A bulk CSV import is a good next addition.
- [ ] Have a CA review the GST invoice format and returns for your shop. E-invoicing applies only above the turnover limit.
- [ ] Test printing on your exact thermal printer model.

## 9. Possible next steps
- Bulk import of the medicine master from Excel, or from a distributor's purchase file (CSV/EDI).
- WhatsApp or SMS bill sharing.
- Substitute-medicine suggestions with the same composition.
- Purchase orders to distributors from the reorder list.
- Hindi / regional-language UI.
