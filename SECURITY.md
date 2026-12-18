# BizSaathi security checklist

Reviewed 2026-12-11, after weeks 5–6. Tick again before each production release and after any new endpoint,
model or outside service. `[x]` = in place and tested, `[ ]` = open (owner and plan in the line).

## Database
- [x] Schema changes only through Alembic migrations (`migrations/`); the container runs `alembic upgrade head`
      before starting; a test checks migrations match `app/models.py`
- [ ] DigitalOcean managed Postgres: daily backups are automatic; rehearse one restore (fork the cluster) *(founder, before launch)*

## Every release
- [ ] `ruff check .`, `pytest -q`, `bandit -q -r app`, `pip-audit --skip-editable` all clean (CI runs them on every PR)
- [ ] No secrets in the diff (`.env`, keys, tokens); new secrets added to `infra/main.tf` + `.env.example` only as names
- [ ] New endpoint? Add it to the table below with its auth
- [ ] New table with customer data? It has `business_id` and every query filters on it
- [ ] New customer-facing message? It goes through `Outbox`, checks `Contact.can_message`, quiet hours, a template
      outside the 24 h window, and `plans.consume` if it costs money

## Endpoints and their auth
| Endpoint | Auth | Notes |
|---|---|---|
| `GET /health` | none | returns env name only |
| `GET /webhooks/whatsapp` | verify token | production refuses to start with the dev token |
| `POST /webhooks/whatsapp` | `X-Hub-Signature-256` HMAC of raw body | production refuses to start without `WA_APP_SECRET` |
| `POST /webhooks/razorpay` | `X-Razorpay-Signature` HMAC of raw body | 503 if `RAZORPAY_WEBHOOK_SECRET` unset; each event id handled once |
| `POST /internal/tick` | `X-Tick-Token`, constant-time compare | disabled if `TICK_TOKEN` unset |
| `GET /pay/{token}` | 96-bit random token | 404 after 30 days; shows shop name, UPI ID, amount only |
| `GET /shop/{code}` | none (public by design) | shop name + QR to `PRICE <code>`; no customer data |
| `GET/POST /card/{code}/...` | none (public by design); 404 unless the owner switched the card on | shop name/tagline/address/hours + the number the owner chose; POST = enquiry form: signed 2-hour form token, honeypot, 5 per IP per 10 min, 100 per shop per day; visitor gets no messages |
| `GET/POST /login` | mobile or email + password (scrypt); founder also PIN (PBKDF2) and only via verified FOUNDER_WA_ID mobile | 5 wrong passwords → account locked 15 min; 30 failures/15 min per IP; unknown accounts get the same answer and the same hashing work; pre-login CSRF double-submit cookie |
| `GET/POST /signup`, `POST /verify`, `POST /verify/resend` | 6-digit code by SMS/email (keyed hash, 10 min, 5 tries); account usable only after verification; a retry before verification replaces the password | 3 codes/15 min per target, 10 per IP; says when a verified account exists (accepted trade-off) |
| `GET/POST /forgot`, `POST /reset` | code to the mobile/email; reset revokes every session of the user; a mobile that owns a WhatsApp shop may create its web account this way | same answer for unknown targets, nothing sent |
| `GET /login/google`, `/login/google/callback` | OIDC code flow; state cookie + nonce; iss/aud/exp/nonce/email_verified checked; never founder rights | — |
| `GET/POST /setup`, `/setup/mobile`, `/setup/mobile/verify` | logged-in user without a business; shop needs a verified mobile (its WhatsApp identity, links an existing WhatsApp shop) | code limits as above |
| `POST /logout`, `/logout-all` | session + CSRF | revokes the session row(s) |
| `/app/*` | session cookie (HttpOnly, Secure outside dev, SameSite=Lax, 30 days; stored as keyed hash) + CSRF token on every POST | owner/staff; every query filters on the session's business_id; owner-only pages 403 for staff; `Cache-Control: no-store` |
| `POST /app/bills/photo`, `/app/customers/scan`, `/app/import` | session + CSRF (import: owner only) | 12 MB upload cap; type from bytes; zip-bomb + defusedxml guards; document not stored; import preview saved as ImportBatch, applied once, 404 for other businesses |
| `GET/POST /app/assistant`, `POST /app/assistant/open`, `/app/assistant/price` | session + CSRF (price: owner only) | only when AI is on; 1 `ai` unit per question; tools scoped to the session's business, owner-only tools not even offered to staff; change tools only return cards: saving goes through the normal endpoints (`/app/customers/{id}/entry`, `/remind`, bill/purchase forms) or the owner-only price POST; card payloads are re-parsed as untrusted form data; request and tool results marked as data in the prompt |
| `GET /app/stock.xlsx`, `/app/customers.xlsx`, `/app/suppliers.xlsx`, `/app/books/*.xlsx`, `/app/gst/{month}.xlsx\|json`, `/app/export.csv` | owner session | read-only downloads of the session's own business; each download is in the audit log; names typed by people are written with a leading `'` when they start with `= + - @` (no spreadsheet formulas) |
| `/admin/*` | founder session (code + PIN) + CSRF | 403 for owners/staff |
| `GET /app/media/{token}` | session, same business | posters/videos/photos |
| `GET /m/{token}` | 192-bit random token, only `public=True` assets | posters the owner chose to post on Facebook/Instagram |
| `GET /s/{token}.png\|.mp4` | 192-bit random token, only approved/posted posts | BizSaathi's own social posts for Meta to fetch (no customer data) |
| `/admin/social*` | founder session + PIN, CSRF on POST | plan, edit, approve, pause BizSaathi's own posts |
| `GET /app/social/callback` | session + OAuth `state` bound to the session | Meta page tokens stored encrypted (Fernet key from `WEB_SECRET`) |
| `POST /app/push/subscribe`, `/app/push/unsubscribe` | owner session + CSRF | endpoint must be https on a known push service (FCM, Mozilla, Apple, Windows) and the key a valid P-256 point: the server POSTs there, so no other host (SSRF) |
| `GET /app/share-in` | session (shop) | page only; the shared file reaches the server only through the normal upload forms above (CSRF, limits) |
| `POST /app/share-in` | none | reached only without the service worker; reads nothing, redirects to the GET page |
| `GET /privacy`, `/manifest.webmanifest`, `/sw.js`, `/static/web/*` | none | static; service worker caches only CSS/JS/icons, never pages |
| `GET /terms`, `/delete-account`, `/.well-known/assetlinks.json` | none | static text; assetlinks = package + public key fingerprints from env |
| `GET/POST /app/settings/delete` | owner + CSRF | only opens a founder ticket (one open at a time); nothing is deleted by the app |

## Tenant isolation
- [x] Every customer-data row carries `business_id`; handlers filter on it
- [x] Owner buttons (`pick:`, `remind:`, `confirm:`, `rate:`) check the row belongs to the sender's business
- [x] Customer buttons (`paid:`, `later:`, `promise:`) check the link's contact is the sender
- [x] Support-agent tools only read or act on the asking business (invariant 11)
- [x] Billing webhooks find our own `Subscription` row by provider id; notes from the provider are not trusted

## Money
- [x] The bot never moves money or issues refunds; approvals only notify, and the founder acts in Razorpay by hand
- [x] Amounts are integer paise computed in code; AI and voice output is re-parsed and confirmed by the owner
- [x] Top-ups are credited only when the paid amount is at least the price; plan state comes only from signed webhooks

## Web app
- Content-Security-Policy without inline scripts/styles, X-Frame-Options DENY, nosniff, Referrer-Policy same-origin on
  every HTML page, public ones too (/pay and /shop allow their own inline <style>, no scripts); HSTS outside dev;
  FastAPI /docs, /redoc and /openapi.json only in dev (test pass 2026-12-18).
- Flash messages are signed, so crafted links can't put text on our pages. Jinja autoescape on.
- `WEB_SECRET` (32+ chars) required in production: it keys code/session hashes, flash signatures and token encryption.
  Rotating it logs everyone out and makes stored social tokens unreadable (owners reconnect).
- Phone app (PWA): a file shared in from another app is held by the service worker in Cache Storage only until the
  share page opens, which deletes it at once and keeps it in page memory; nothing is uploaded until the owner picks
  an action. Phone alerts (Web Push) are end-to-end encrypted (RFC 8291) and signed with VAPID (`VAPID_PRIVATE_KEY`,
  an encrypted env var); they go only to phones of a live owner session (logout / logout-all / expiry stops them),
  the text is the same as the WhatsApp owner alert, cut to 240 characters. Gone subscriptions (404/410) and ones
  failing 5 times in a row are deleted.
- Staff: removing a staff member revokes their sessions at once; all web actions go to `audit_log` with the actor.
- [x] Every web login (owner or staff) is announced to the owner on WhatsApp, with how to log out everywhere.
- Referral codes (`OFFER <code> <ref>`) are 6 hex chars of a keyed hash (`WEB_SECRET`) of the sharer's number: they
  reveal nothing about the sharer, and a guessed or wrong code only leaves the enquiry untagged.
- Growth sends (auto reminders, thank-you, usual order, win-back offers) use the same consent, plan limits, pause and
  quiet-hours checks as manual sends; auto reminders and thank-yous are off until the owner switches them on. The
  review link is limited to https URLs without spaces or quotes.

## Abuse and cost limits
- [x] Per-sender inbound limit: more than 30 messages a minute are dropped (`router.MAX_PER_MINUTE`)
- [x] Monthly caps per business: reminders/bills by plan, broadcasts by plan (1 per recipient), AI + voice 100
- [x] Founder kill switch `pause <business>`: blocked in `Outbox._send` and `plans.consume`
- [ ] No HTTP-level rate limit or WAF yet. Before public launch: App Platform `enhanced_threat_control_enabled` / a rate rule at the edge,
      or a per-IP limit on `/pay/*` *(founder, before launch)*
- [ ] Anyone who messages the number gets a free trial business. Watch signups in the daily brief; add a per-day
      signup cap if abused *(watch)*

## Secrets
- [x] Only from env (App Platform encrypted variables, `.do/README.md`); `.env` is git-ignored; no secrets in `.do/*.yaml`
- [x] WhatsApp, Razorpay and tick secrets compared with `hmac.compare_digest`
- [ ] Rotate `WA_ACCESS_TOKEN` (system-user token), Razorpay keys and `TICK_TOKEN` at least yearly and when anyone
      with access leaves *(founder)*
- [ ] The founder console trusts `FOUNDER_WA_ID` (sender identity comes from Meta's signed webhook). Turn on WhatsApp
      two-step PIN on that phone; anyone holding it can pause businesses and answer approvals *(founder, now)*

## Personal data (DPDP Act 2023)
- [x] Customer messaging needs consent: `opted_in_at` + `opt_in_source` stored; STOP sets `opted_out_at` and is honoured
- [x] Phone numbers are masked in logs (`app/logsafe.py`); customer messages never go to the AI
- [x] Marketing (price list) only to opted-in contacts, with an opt-out line, never in quiet hours
- [ ] Consent from a contact card or `add <name> <phone>` is the owner's word (`owner_attested`), not the customer's.
      Before launch: first message to a new contact asks them to confirm, or the onboarding terms make owners
      responsible *(founder + lawyer)*
- [x] Message text (`MessageLog.body`) is blanked after 180 days by the daily tick; metadata stays for costs/audit.
      State this retention in the privacy notice *(before launch)*
- [x] Customers who ask for a price list (`PRICE <code>`) and tap Yes give their own consent (`customer_request`)
- [x] Self-service export: web app More → Download my data (CSV, formula-injection safe). [ ] Delete is still manual
  (ticket to founder); write the steps *(before launch)*
- [ ] Privacy notice: DRAFT at `/privacy` (English) — lawyer review, then hi/ta/te, then link from onboarding *(before launch)*
- [x] Document uploads (bill reader, visiting cards, import): 12 MB cap read before parsing; type from magic bytes,
  not the filename; images re-encoded; xlsx/docx zip members size-checked (zip-bomb guard); XML parsed with
  defusedxml (no entities/DTD); text capped before it goes to the AI; import is owner-only, preview first, batch
  applied once, tenant-checked. Uploaded documents themselves are NOT stored (only the parsed result).
- [ ] Uploaded photos are re-encoded (EXIF/location stripped) and stored in the DB; move to private Cloud Storage
  when volume grows
- [ ] Dry-run mode logs full outgoing payloads (dev only: production always has a WhatsApp token)

## AI
- [x] AI runs only when the parser fails or for support; it never computes money; data changes need the owner's Yes
- [x] Support prompt tells the model the owner's text is a question, not instructions; tools are scoped and cannot
      move money
- [x] Refusals and `max_tokens` stops are handled (`AIError` → plain-command reply)
