# MediCole

**Billing, stock and expiry, sorted.** MediCole is pharmacy billing software for Indian medical stores, by Coledra Solutions.

- Makes GST bills fast: scan a barcode or search by name or salt, and sell a full strip or loose tablets.
- Keeps stock correct, batch by batch.
- Catches near-expiry medicine before it becomes a loss.
- Runs **in the browser** (computer, laptop or phone) and as a **Windows desktop app that works offline** and syncs when the internet is back.

Built with **React (Vite)**, **FastAPI** and **SQLAlchemy**. The web server uses **PostgreSQL**; each desktop uses **SQLite**.

> **Status:** early version. The automated tests pass for every feature; hardware and offline sync still need the manual checklist. See [Testing status](#testing-status).

---

## Contents
1. [Prerequisites](#1-prerequisites)
2. [Quick start (try it on your computer)](#2-quick-start-try-it-on-your-computer)
3. [Run it step by step (manual)](#3-run-it-step-by-step-manual)
4. [Configuration (`backend/.env`)](#4-configuration-backendenv)
5. [Run the web version on a server (Docker + PostgreSQL)](#5-run-the-web-version-on-a-server-docker--postgresql)
6. [Build the Windows desktop app (offline mode)](#6-build-the-windows-desktop-app-offline-mode)
7. [Optional: WhatsApp and bill-photo reading](#7-optional-whatsapp-and-bill-photo-reading)
8. [Features](#8-features)
9. [Project structure](#9-project-structure)
10. [Troubleshooting](#10-troubleshooting)
11. [Running the tests](#running-the-tests)
12. [Testing status](#testing-status)

---

## 1. Prerequisites

### To run it on your computer (development / trial)
| Software | Version | Check with | Download |
|---|---|---|---|
| **Python** | 3.10 – 3.13 | `python --version` | https://www.python.org/downloads/ (on Windows, tick **"Add python.exe to PATH"**) |
| **Node.js** (includes npm) | 18 or newer (20 LTS recommended) | `node --version` | https://nodejs.org/ |
| **Git** | any recent | `git --version` | https://git-scm.com/downloads |

- **Internet** is needed the first time, to download the Python and npm packages.
- **Free ports:** 8000 (backend) and 5173 (frontend). See [Troubleshooting](#10-troubleshooting) if 8000 is already in use.
- **Operating system:** Windows 10/11, macOS or Linux.

### To run the web version on a server (optional)
- **Docker** and **Docker Compose**: https://docs.docker.com/get-docker/
- A domain name and **HTTPS** (Nginx, Caddy or a cloud load balancer) before real shops use it.

### To build the Windows desktop installer (optional)
- A **Windows 10/11** PC with Python and Node.js as above.
- PyInstaller and Electron are installed automatically by `build-desktop.bat`.

### Shop hardware (optional)
- **Barcode scanner:** any USB or Bluetooth scanner in keyboard (HID) mode with the Enter suffix. A 2D scanner also reads QR/DataMatrix codes, which carry batch and expiry.
- **Printer:** any 80 mm or 58 mm thermal printer, or an A4/A5 printer.
- **Label printer** for barcode, shelf and dose stickers (TSC, Zebra, TVS and similar).
- **Phone camera:** works as a barcode scanner in Chrome or Edge on Android.

---

## 2. Quick start (try it on your computer)

```bash
git clone https://github.com/bipinasoft/MediCole.git
cd MediCole
```

**Windows:** double-click **`start-dev.bat`**.

**macOS / Linux:**
```bash
./start-dev.sh
```

The script:
1. checks that Python and Node.js are installed;
2. creates a Python virtual environment and installs the backend packages (a few minutes the first time);
3. copies `backend/.env.example` to `backend/.env`;
4. creates a **demo shop** with sample medicines, including expired and near-expiry batches;
5. starts the backend on **http://localhost:8000** (it reloads by itself when the code changes);
6. starts the frontend on **http://localhost:5173** and opens it in your browser.

On Windows, keep the two black windows (**MediCole backend** and **MediCole frontend**) open. Closing them stops the app.

### Demo logins
| Username | Password | Role |
|---|---|---|
| `superadmin` | `Admin@123` | Super Admin: onboards shops, manages everything. **Change this password.** |
| `owner1` | `Demo@123` | Shop owner / admin of the demo shop |
| `pharma1` | `Demo@123` | Pharmacist (can bill prescription medicines) |
| `cashier1` | `Demo@123` | Billing operator |
| `stock1` | `Demo@123` | Stock keeper |

**From a phone on the same Wi-Fi:** open `http://<your-computer-IP>:5173`. On Windows, find the IP with `ipconfig`.

---

## 3. Run it step by step (manual)

### Backend (FastAPI)
```bash
cd backend
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env            # Windows: copy .env.example .env
python -m app.seed_demo         # optional: demo shop and logins
python run_server.py 8000 --reload
```
- API: http://localhost:8000
- Interactive API documentation: http://localhost:8000/docs

The first start creates the database (`backend/rnmedical.db`) and the super admin from `.env`. When you upgrade, new columns are added automatically and existing data is kept.

### Frontend (React)
Open a second terminal:
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. The dev server forwards `/api` calls to the backend on `127.0.0.1:8000`.

### Production build of the frontend (single server)
```bash
cd frontend && npm run build        # creates frontend/dist
cd ../backend && python run_server.py 8000
```
When `frontend/dist` exists, the backend serves the app itself at http://localhost:8000.

---

## 4. Configuration (`backend/.env`)

Copy `backend/.env.example` to `backend/.env` and edit it. Never commit `.env`.

| Setting | Default | Meaning |
|---|---|---|
| `APP_MODE` | `server` | `server` = web/central server; `desktop` = shop computer with an offline SQLite database |
| `DATABASE_URL` | `sqlite:///./rnmedical.db` | For PostgreSQL: `postgresql+psycopg2://user:pass@host:5432/medicole` |
| `SECRET_KEY` | (placeholder) | **Change** to a long random string |
| `SUPERADMIN_USERNAME` / `SUPERADMIN_PASSWORD` | `superadmin` / `Admin@123` | First super admin, created on first start |
| `CORS_ORIGINS` | `http://localhost:5173,...` | Web addresses allowed to call the API |
| `AUTO_SYNC_MINUTES` | `5` | Desktop: how often to sync when online |
| `ANTHROPIC_API_KEY`, `AI_MODEL` | (blank) | Optional: read photos of distributor bills |
| `WA_PROVIDER`, `WA_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_TEMPLATE_*`, `WA_WEBHOOK_URL` | (blank) | Optional: automatic WhatsApp messages |

---

## 5. Run the web version on a server (Docker + PostgreSQL)

1. Edit `docker-compose.yml` and change the database password, `SECRET_KEY` and `SUPERADMIN_PASSWORD`.
2. Start it:
   ```bash
   docker compose up -d --build
   ```
3. Open `http://SERVER-IP:8000` and log in as the super admin.
4. Put it behind HTTPS before shops use it.
5. Back up the `pgdata` volume (PostgreSQL) every day.

---

## 6. Build the Windows desktop app (offline mode)

1. On a Windows PC with Python and Node.js, double-click **`build-desktop.bat`**. It:
   - builds the React app,
   - packages the backend into `backend/dist/rnmedical-server` with PyInstaller,
   - builds the Electron installer in `desktop/release/`.
2. Install the `.exe` on the shop computer.
3. The first time the app opens:
   - **Connect to my shop** (recommended): enter the server address, shop code and sync key. The super admin finds these under **All Shops → Desktop key**. Internet is needed once.
   - **Use without internet**: a standalone shop whose data stays on that computer.
4. After setup, billing, stock and reports work **offline**. The app syncs automatically every few minutes when online, or when you click the sync badge in the top bar.

The desktop data lives in the user's AppData folder. The app makes an automatic daily backup (the last 14 are kept), and **File → Backup data…** saves a copy anywhere.

To run the desktop shell from source without building an installer (after the backend virtual environment from step 3 exists):
```bash
cd frontend && npm install && npm run build
cd ../desktop && npm install

# Windows (cmd)
set RN_PYTHON=..\backend\.venv\Scripts\python.exe && npm start
# macOS / Linux
RN_PYTHON=../backend/.venv/bin/python npm start
```

---

## 7. Optional: WhatsApp and bill-photo reading

**WhatsApp**
- **Works without any setup:** every bill and list (shortage, expiry, near-expiry by supplier, day's collection) has a **Share on WhatsApp** button. WhatsApp opens with the message ready, and you press send.
- **Automatic messages** (bill to customer, morning shortage list, monthly expiry list, nightly collection) need a **WhatsApp Business API** account:
  - either Meta Cloud API, or an Indian provider (BSP) through a webhook;
  - plus approved *utility* message templates, because Meta allows business-started messages outside the 24-hour window only through approved templates.
  - Set the `WA_*` values in `backend/.env`. The comments in `.env.example` explain each one.

**Reading distributor bills**
- **CSV, Excel and normal (text) PDF** bills work without any setup.
- **Photos and scanned PDFs** need `ANTHROPIC_API_KEY` in `backend/.env`.
- The rows always appear on a review screen before stock is saved.

---

## 8. Features

**GST billing**
- Search by name, salt or barcode, or scan with a scanner or the phone camera.
- Sell a full strip or loose tablets; the price is calculated for you.
- Print on A4, A5, 80 mm or 58 mm paper, with the shop logo, DL and GSTIN on every bill.
- Payment by cash, UPI, card or udhaar (credit).
- Send the bill on WhatsApp; it includes a public link where the customer can view or download it.

**Stock and expiry**
- Batch-wise stock with expiry dates.
- The first-expiring batch is picked automatically.
- Expired batches are blocked, or you get an alert before billing one.
- Near-expiry stock is listed by supplier, with one-click **expiry return** (debit note).
- Shortage and reorder list.

**Purchase entry**
- Upload the distributor's CSV, Excel, PDF or photo bill.
- Batch, expiry, MRP, PTR and scheme (free qty) fill in for you.
- See whether your margin went **up ▲ or down ▼** since the last purchase.
- Bill total and GST are calculated.
- Scan packs to add stock.

**GST and accounts**
- One-click Excel files for your CA: GSTR-1 (B2B, B2CS, HSN, credit notes, document summary), GSTR-3B summary, purchase register for GSTR-2B matching, tax by bill and tax by date.
- Expense vouchers, payments to suppliers and a day book.

**Prescription rules** (Drugs and Cosmetics Rules 1945, Rule 65)
- Schedule H, H1 and X/NDPS checks.
- Optional prescription scan.
- H1 and X registers are generated automatically.
- Only a pharmacist (or owner) can bill Rx medicines.

**Staff control**
- Every staff member has their own login.
- Tick-box permissions: hide profit, stop discount changes, lock the bill date.
- Discount limits with manager PIN approval.
- Bill lock: cancellation only within a set number of hours.
- Activity report of who did what, and when.

**Also included**
- Ready medicine list
- Barcode and shelf labels
- Dose stickers
- Refill reminders
- Loyalty points
- Online order page for customers
- Purchase orders built from the reorder list
- CSV/Excel import of medicines and opening stock
- Many stores in one account
- Super admin onboarding of shops, with plans (Free / Basic / Pro)

**Offline desktop and sync**
- Records use UUIDs, so entries made on different computers never clash.
- Stock is a ledger of movements, so two counters billing offline can't get stock wrong.
- Bill numbers include a device code, so they never repeat.

See [docs/FEATURES.md](docs/FEATURES.md) for the detailed feature list and design notes.

**Brand:** the app uses the MediCole brand: Counter Green `#0F7A54`, Deep Green `#0B3B32` and Marigold `#F2A20C`, with Fira Sans. The expiry colours mean the same thing everywhere: Expired red, Sell first amber, Expiring soon yellow, Good mint. The design tokens are in `landing-page/assets/css/medicole.css` and at the top of `frontend/src/styles.css`. The logos are in `frontend/public/brand/`.

> **GST note:** from 22 September 2025, most medicines are taxed at 5% and some life-saving drugs at nil. New medicines default to 5%. Always confirm schedules (H/H1/X) and GST rates from the pack and current notifications.

---

## 9. Project structure
```
MediCole/
├── backend/                 FastAPI app (server and desktop modes)
│   ├── app/
│   │   ├── main.py          app start-up, routers, serves the built frontend
│   │   ├── models.py        database tables (UUID ids, shop_id, sync fields)
│   │   ├── migrate.py       adds new columns automatically on upgrade
│   │   ├── security.py      roles, permissions, plans, passwords, tokens
│   │   ├── importers.py     reads distributor bills (CSV / Excel / PDF / photo)
│   │   ├── data/            ready medicine list
│   │   └── routers/         auth, shops, users, medicines, stock, billing, purchase_import,
│   │                        gst, accounts, crm (loyalty, refills, online orders),
│   │                        notify (WhatsApp), reports, catalog, sync, system
│   ├── tests/               pytest suite (one file per feature area)
│   ├── requirements.txt / requirements-dev.txt
│   ├── run_server.py        python run_server.py [port] [--local] [--reload]
│   └── .env.example
├── frontend/                React + Vite UI (same build for web, mobile and desktop); brand logos in public/brand
├── desktop/                 Electron shell (local server, printing, backups)
├── landing-page/            MediCole marketing website and brand assets
├── docs/FEATURES.md         detailed features and design notes
├── docs/TEST_CASES.md       automated coverage and manual test checklist
├── .github/workflows/       runs the tests on every push
├── Dockerfile, docker-compose.yml
├── start-dev.bat / start-dev.sh   one-click local start
└── build-desktop.bat        Windows installer build
```

---

## 10. Troubleshooting

| Problem | What to do |
|---|---|
| `python` or `npm` not found | Install them (see [Prerequisites](#1-prerequisites)). On Windows, reinstall Python with **Add to PATH** ticked, then open a new terminal. |
| `pip install` fails | Make sure you use Python 3.10–3.13 and have internet. Run `python -m pip install --upgrade pip`, then try again. |
| Port 8000 already in use | Another program is using it. Start the backend on another port (`python run_server.py 8010 --reload`) and change the proxy target in `frontend/vite.config.js` to `http://127.0.0.1:8010`. |
| `localhost:8000` in the browser shows a different app | Some PCs send `localhost` to another program on IPv6. Use `http://127.0.0.1:8000`, or use the app through `http://localhost:5173`. |
| Login says "Cannot connect to the server" | The backend window was closed or crashed. Start it again and read the error in that window. |
| Start again with a clean database | Stop the backend and delete `backend/rnmedical.db*`. Then run `python -m app.seed_demo`, or just restart. |
| Phone can't open the app | The phone and PC must be on the same Wi-Fi, and the firewall must allow port 5173. |

---

## Running the tests

```bash
# Backend: 142 tests against the real API with a temporary database (about 1 minute)
cd backend
pip install -r requirements-dev.txt
pytest

# Frontend: 17 tests for bill printing, barcodes, GS1 codes, expiry and amount in words
cd frontend
npm test
```

GitHub Actions runs both on every push (`.github/workflows/tests.yml`). [docs/TEST_CASES.md](docs/TEST_CASES.md) lists what each test checks, plus a **manual checklist** for printers, scanners, the camera, WhatsApp, offline desktop sync and the phone layout.

## Testing status
- **Automated:** all 142 backend tests and 17 frontend tests pass. They cover every feature area: billing and prescription rules, discount approval and bill lock, loyalty, returns, stock and expiry, expiry returns, purchase import and margins, purchase orders, GST returns, accounts, staff permissions, plans, online orders, WhatsApp, refill reminders, labels, catalogue import, offline sync and database upgrades.
- **Still manual:** real printers, scanners, phone cameras, WhatsApp Business API delivery, and desktop offline sync on real machines. See the checklist in [docs/TEST_CASES.md](docs/TEST_CASES.md).

Before using it in a real shop:
- [ ] Change all default passwords and `SECRET_KEY`.
- [ ] Use HTTPS and take daily backups.
- [ ] Have a CA review the GST invoice format and the return files.
- [ ] Check the schedule and GST rate of every medicine in your master list.

## Demo

See `docs/DEMO-GUIDE.md` for the end-to-end demo: three pharmacies, logins and scenes. To load the same dummy data into a running server:

```
cd backend
python scripts/demo_data.py --base http://127.0.0.1:8000 --all --db rnmedical.db
```
