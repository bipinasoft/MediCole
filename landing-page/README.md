# MediCole landing page and brand kit

| File | What it is |
|---|---|
| `index.html` | Landing page with every software feature |
| `style-guide.html` | Visual brand style guide |
| `brand-guidelines.md` | The same rules as plain text |
| `assets/logo/` | All logo versions as SVG, with PNGs in `png/` |
| `assets/icons/` | Favicons, app icons and the icon set (`medicole-icons.svg`) |
| `assets/social/` | Social sharing image, 1200 × 630 |
| `assets/fonts/` | Fira Sans (SIL OFL) |
| `assets/css/medicole.css` | Brand tokens and shared components |
| `assets/css/landing.css`, `style-guide.css` | Page styles |
| `assets/js/landing.js` | Bill animation, expiry rack filter, demo form |
| `site.webmanifest` | App manifest |

To preview, double-click `index.html`. No build step is needed, and the pages are plain static files that any web host can serve.

## Update before going live

1. **Demo form email.** In `index.html`, change `data-email="sales@coledrasolutions.com"` on the `<form id="demoForm">` to your real sales address. The form currently opens the visitor's email app. To collect leads directly, point it at a FastAPI endpoint instead.
2. **Social image URL.** Make `og:image` an absolute URL (for example `https://yourdomain/assets/social/medicole-og-image.png`) once the domain is set.
3. **Sample bill details.** The shop name, GSTIN, licence numbers and pharmacist on the sample bills are made up for illustration.
4. **Trademark.** Run a trademark search for "MediCole" in Class 9 and Class 42 (software) before registering it.
