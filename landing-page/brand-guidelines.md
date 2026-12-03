# MediCole brand guidelines

**MediCole**: pharmacy billing, stock and expiry management for Indian medical stores.
A product of **Coledra Solutions Pvt. Ltd.** Version 1.0, December 2026.

To see the full visual guide, open `style-guide.html` in a browser.

---

## 1. Name

- **Medi** stands for the medical store and its medicines. **Cole** comes from Coledra.
- Always write it as one word with two capitals: **MediCole**. Never write Medicole, Medi Cole, MEDICOLE or Medi-Cole.
- Endorsement line: **MediCole by Coledra Solutions**.

| Use | Line |
|---|---|
| Primary tagline | Billing, stock and expiry, sorted. |
| Hero line | The billing counter that never lets an expired strip leave your shop. |
| Hindi | स्कैन करें, बिल बनाएं, एक्सपायरी से बचें। |

## 2. Logo

The mark combines a **chemist's cross**, a **torn receipt edge** on the lower arm (billing) and a **marigold dot** (the "sell first" expiry alert).

| File | When to use |
|---|---|
| `medicole-logo-primary.svg` | The default: website, app header, invoices |
| `medicole-logo-endorsed.svg` | Brochures, proposals, footer ("by Coledra Solutions") |
| `medicole-logo-stacked.svg` | Square spaces, posters, standees |
| `medicole-mark.svg` | App icon, favicon, social avatar |
| `*-reversed.svg` | On Deep Green or Counter Green backgrounds |
| `*-mono-black.svg` / `*-mono-white.svg` | One-colour printing, thermal bills, stamps |

- **Clear space:** keep a gap of half the mark's height on every side.
- **Minimum size:** horizontal logo 120 px or 30 mm, mark 16 px or 6 mm.
- **Don't** stretch, rotate, recolour, add effects to, or place the logo on Marigold or busy backgrounds.

## 3. Colour

| Name | Hex | Role |
|---|---|---|
| Counter Green | `#0F7A54` | Primary: buttons, links, the mark |
| Deep Green | `#0B3B32` | Dark surfaces, footer |
| Marigold | `#F2A20C` | "Sell first", logo dot, call to action on dark backgrounds |
| Mint | `#DDF3E8` | Tints, OK status |
| Expiry Red | `#D13C2F` | Expired items, errors, blocks only |
| Paper | `#F4F8F5` | Page background |
| Ink | `#13201C` | Text |
| Slate | `#55655F` | Secondary text |
| Line | `#D5E0DA` | Borders |

**Expiry status colours.** Each status means the same thing everywhere in the product and in marketing.

| Status | Default rule | Background / Text |
|---|---|---|
| Expired | Past its date | `#FDE8E5` / `#A3271D` |
| Sell first | 30 days or less | `#FFF4DC` / `#8A5A00` |
| Expiring soon | 31–90 days | `#FFF9E8` / `#6E5A12` |
| Good | More than 90 days | `#DDF3E8` / `#0B5E40` |

Every text pair meets WCAG AA (at least 4.5 : 1). Never put white text on Marigold.

## 4. Typography

- **Fira Sans** for everything (400–800). It is included in `assets/fonts` under the SIL OFL licence.
- **Mukta** for Hindi and other Devanagari text.
- **Fira Mono** only for bills, bill numbers and barcodes.
- Use sentence case for headings. Body text is 18 px on the web and at least 16 px in the app.
- Write money as ₹1,25,000 with Indian digit grouping.

## 5. Voice

Write the way an experienced pharmacist talks to a new counter assistant: **plain, exact, calm**.

- Use the counter's own words: strip, batch, expiry, bill, udhaar, rack.
- Say what happened and what to do next. Don't apologise, don't use exclamation marks in alerts, and don't use hype.
- Write *"Batch PT2208 is expired. MediCole billed PT2311 instead."*, not *"Error: Invalid batch selection!"*
- Button labels name the action, for example "Save and print", never "Submit".

## 6. For developers

`assets/css/medicole.css` holds all the tokens as CSS variables (`--mc-green`, `--mc-t-base`, …) and the shared components: `.mc-btn`, `.mc-tag--expired|sellfirst|soon|ok`, `.mc-sch--otc|h|h1|x`, `.mc-key` and `.mc-input`. Use the same file in the React app so that the product and the website stay identical.
