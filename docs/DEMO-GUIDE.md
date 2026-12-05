# MediCole – end-to-end demo

**Video:** `MediCole-demo.mp4`, about 10½ minutes, 1440×900, with on-screen captions for every step.

The video was recorded from the real MediCole application: the same backend and screens that are in `D:\claude-code\rn-medical-store` and on GitHub. Nothing is mocked except two things:

- **Printing:** bills, debit notes, labels and dose stickers appear in an on-screen **print preview**. On the shop computer they would go to the printer.
- **WhatsApp:** messages appear in a **WhatsApp preview** instead of opening WhatsApp.

**All pharmacies, people, phone numbers, GSTINs, licence numbers, prices and the prescription are dummy demo data.**

---

## The story in the video

| # | Scene | What you see |
|---|---|---|
| – | Intro | MediCole title card and the list of everything the demo covers |
| 1 | **Super Admin** | Logs in. Two pharmacies are already live (**Arogya Pharmacy**, Bengaluru, *Basic*; **Care Plus Chemists**, New Delhi, *Free*). Onboards **Shree Ganesh Medical & General Stores**, Pune, on camera: GSTIN, drug licences (Form 20/21), pharmacist, bill prefix, plan *Pro*, owner login. Shows the desktop sync key and all users across the shops. |
| 2 | **New pharmacy setup** | The owner (Ramesh Nair) logs in to the empty shop and sets: logo, UPI ID, loyalty points, online orders, WhatsApp number. Staff control rules. Adds pharmacist **Priya** (tick-box permissions: cannot see profit, cannot cancel bills) and counter operator **Rahul**. Sets his own approval PIN. |
| 3 | **Ready medicine list** | 78 common Indian medicines added in one click; search by brand or salt, with schedule badges. |
| 4 | **Purchase by uploading the distributor bill** | Adds supplier Shree Pharma Distributors and uploads their CSV bill: batch, expiry, MRP, PTR and free qty are filled in, every line is matched to a medicine, short-expiry rows are flagged, and the total and GST are calculated. Then a second bill from Mahalaxmi Medical Agencies: the margin shows **▲ (Dolo 650 cheaper)** or **▼ (Pan 40 dearer, no free qty)** against the last purchase. |
| – | *One week later* | Demo data: about 35 bills over 7 days (cash/UPI/card/udhaar), regular customers, H/H1 bills, expenses, an online order; one old batch has expired. |
| 5 | **Dashboard** | Today's sale, expired / sell-first / expiring counts, shortage, 7-day trend, "Sell these first" list. |
| 6 | **Stock & expiry** | Batch-wise balance stock with colour status, shortage list, **near-expiry list by party**, **send for expiry return → debit note**, WhatsApp to the party, returns sent. |
| 7 | **Purchase orders** | Reorder suggestions grouped by supplier → purchase order sent on WhatsApp. |
| 8 | **Labels** | Shop barcode created and barcode labels printed (38×25 mm). |
| 9–11 | **Pharmacist billing** | Barcode scanning (scan twice = 2 strips), salt search ("calcium" → Shelcal), **loose tablets**, **Schedule H medicine** (Augmentin) needs a doctor, a **prescription scan** and "prescription seen", a **dose** (1-0-1 after food), the **regular customer's loyalty points** redeemed, paid by UPI, **80 mm GST bill** with logo, DL, GSTIN, batch, expiry and Rx mark, **bill on WhatsApp**, **dose sticker**. |
| 12 | **Staff control** | Counter operator Rahul is **blocked from billing an Rx medicine**; gives a 20% discount → **owner approves with his PIN**; the bill date is locked. |
| 13 | **Online order** (phone) | A customer orders from the shop's public page on her phone, with a prescription photo and home delivery → the owner accepts (WhatsApp to the customer) → **Make bill** → the order becomes READY. |
| 14 | **GST** | **GSTR-1** (B2B, B2CS, HSN, credit notes, docs) and the **Excel for the CA**, **GSTR-3B**, purchase register for **GSTR-2B**, tax by bill. |
| 15 | **Reports** | Day-wise sales by payment mode, **profit**, **Schedule H1 register**, **activity report** filtered to discount approvals. |
| 16 | **Expenses** | Day book (money in/out by mode), expenses by category. |
| 17 | **Customers & WhatsApp** | **Refill reminders** with a WhatsApp reminder, loyalty points, udhaar dues, WhatsApp reports (the day's collection message). |
| 18 | **Many pharmacies** | Arogya's owner sees only Arogya's data (Basic plan); Care Plus (Free plan) sees that GST returns need Basic; the Super Admin sees all shops and opens one. |
| 19 | **Billing on a phone** | Same app on a phone: bill lines become cards; saved and printed. |

---

## Logins used in the demo

| Who | Username | Password |
|---|---|---|
| Super Admin | `superadmin` | `Admin@123` |
| Shree Ganesh – owner | `ganesh.owner` | `Ganesh@123` (approval PIN `2580`) |
| Shree Ganesh – pharmacist | `priya.pharma` | `Demo@123` |
| Shree Ganesh – counter | `rahul.counter` | `Demo@123` |
| Shree Ganesh – accounts | `meera.accounts` | `Demo@123` |
| Arogya Pharmacy – owner | `arogya.owner` | `Demo@123` |
| Care Plus Chemists – owner | `careplus.owner` | `Demo@123` |

## Run the same demo on your PC

1. Start MediCole: double-click `start-dev.bat`.
2. In a second terminal, load the same dummy data:
   ```
   cd backend
   .venv\Scripts\python scripts\demo_data.py --base http://127.0.0.1:8000 --all --db rnmedical.db
   ```
   This creates the three pharmacies, their staff and stock, both distributor bills, and a week of bills.
3. Open http://localhost:5173 and log in with any account above.

The sample files used in the video are in `backend/scripts/demo_files/` and in this folder's `demo-files/`:
- the two distributor CSV bills;
- the Shree Ganesh logo;
- the sample prescription.

## Screenshots
The `screenshots/` folder has a still image of each key moment from the video.

## Bugs found while preparing this demo (fixed)
- An owner could not save their own profile, for example to set an approval PIN. The screen sent the role-default setting, and the server read it as a permission change.
- The Reports screen went blank when switching to Profit or the Activity report: it drew the new report using the previous report's data.
- Refill reminders said "in 1 days"; now "in 1 day".
- Hindi text now uses the brand font Mukta, which is bundled with the app.
