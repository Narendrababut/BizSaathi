# BizSaathi — CLAUDE.md

WhatsApp-first AI business assistant for Indian small businesses (retail, wholesale, real estate,
clinics) at ₹100–200/month. Built by one founder with Claude Code. Read this file first; then read
only the files the task needs.

## Stack
- Python 3.12, FastAPI, SQLAlchemy 2.0 (SQLite locally/tests, managed Postgres in staging/prod)
- WhatsApp Cloud API (Meta Graph API) via httpx; fpdf2 for bill PDFs; segno for UPI QR codes
- AI: Claude (`anthropic` SDK, model from `AI_MODEL`, default claude-opus-5-5, server-side refusal fallbacks on;
  each shop also has its own switch Business.ai_on in Settings, off by default: see `models.shop_ai`);
  voice notes: Sarvam speech-to-text (`saaras:v4`). Both optional: with AI_ENABLED=false typed commands still work
- Hosting: DigitalOcean App Platform, Bangalore (`.do/README.md`): app `bizsaathi` = staging (deploys main,
  https://whale-app-3nqe2.ondigitalocean.app), bizsaathi-pilot (real shops testing, own db bizsaathi_pilot, ENV=pilot,
  not created yet; deploys branch `pilot`) and bizsaathi-prod (not created yet; deploys branch `production`, moved by
  Actions "Promote to production"), managed Postgres cluster db-pgsql-blr1-00702 (BLR1). Built-in scheduler TICK_INTERVAL=300 (one instance per app). Secrets = encrypted app env vars.
  (`infra/gcp/main.tf` = unused Google Cloud alternative.)
- GitHub Actions: `ci.yml` (tests + lint + security scan on every PR), `deploy.yml` = "Promote to pilot or production"
  (manual Run workflow with target + a checked SHA moves branch `pilot` or `production`; older SHA = rollback). main → staging is DigitalOcean's own deploy-on-push

## Commands
- Install: `python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"`
- DB migration after changing models.py: `.venv/Scripts/alembic revision --autogenerate -m "what changed"` (run
  against a db at head), review the file, commit it. tests/test_migrations.py fails until you do.
- Run: `.venv/Scripts/uvicorn app.main:app --reload`
- Test: `.venv/Scripts/pytest -q` (~2 min: use a 400 s timeout; never pipe to tail before `&& git commit`: it hides the exit code) · Lint: `.venv/Scripts/ruff check .` · Scan: `.venv/Scripts/bandit -q -r app`
- **Simulator** (no Meta account needed): `.venv/Scripts/python -m app.scripts.chat`. Commands: `/as <num>`,
  `/b <button-id>`, `/card <name> <phone>`, `/tick +1d`. Uses simulator.db; PDFs go to sim_out/.
- Send test template: `.venv/Scripts/python -m app.scripts.send_test --to 91XXXXXXXXXX`
- Live AI check (needs `ant auth login` or ANTHROPIC_API_KEY; costs paise): `.venv/Scripts/python -m app.scripts.ai_smoke`
- Regenerate TEMPLATES.md after editing templates: `.venv/Scripts/python -m app.scripts.templates_md`
- Simulator extras: `/voice <words>` simulates a voice note; set AI_ENABLED=true in .env for AI fallback/support

## File map
- `app/accounts/` — web login accounts: `service.py` (sign-up, codes, lockout, reset, link a verified mobile to its
  WhatsApp shop/staff invite, create business), `passwords.py` (scrypt), `senders.py` (MSG91 SMS / SMTP, dry-run),
  `google.py` (OIDC). Owner of a business ALWAYS has a verified mobile (= Business.owner_wa_id)
- `app/web/` — owner web app (PWA): `auth.py` login/sign-up/forgot/Google/setup (+ founder PIN), `deps.py` Viewer/CSRF/render/flash,
  `pages.py` dashboard/customers/bills/pricelist/leads/plan/settings/staff/export, `promote.py`, `admin.py` (founder),
  `public.py` manifest/sw/privacy/security headers, `strings.py` web text (4 languages), `templates/`, `static/`
  (`app.js` = all browser code, `sw.js` = service worker), `phone.py` push on/off + share-in page, `webpush.py`
  Web Push crypto (RFC 8291/8292 on `cryptography`, allow-listed push hosts); `app/bot/push.py` owner alerts to phones
  (called from Outbox.notify_owner, never raises; VAPID_* env, keys from `app.scripts.vapid_keys`)
- `app/promote/` — `media.py` posters (Pillow + Noto fonts) and MP4 (imageio-ffmpeg), `social.py` Facebook/Instagram
- `app/bot/sending.py` — broadcast + bill-sending rules shared by bot and web (`only=` audience filter);
  `app/bot/offers.py` — `OFFER <code> [ref]` (+ referral share link, promo code generator)
- `app/engines/growth.py` — read-only: lapsed (win-back), reorder_due (buying rhythm), is_cold, week numbers,
  today_actions; `app/engines/festivals.py` — festival dates (RECHECK EVERY DECEMBER);
  `app/bot/growth.py` — daily run 10-20 h IST from tick (festival drafts, auto reminders gentle->firm->call,
  thank-you+review, reorder alert, Sunday weekly summary), send_reorder, lead reply nudge (job `lead_nudge`)
- Growth agent (founder: "agent to reach the first 100 paying shops"): `app/engines/referrals.py` (sources ?src=&tag=
  kept in cookie bs_src until /setup -> Business.signup_source/signup_tag; /join/<Business.code> invite ->
  Business.referred_by_id; on_first_payment from billing.service.apply_event = REFERRAL_REWARD_DAYS free days to the
  inviter (and the invited shop if REFERRAL_REWARD_BOTH), Business.bonus_days when the plan is over, apply_bonus on the
  next paid period); `app/web/growth.py` (public landing page `/`, Tamil first, logged-in -> /app; /join/{code};
  owner /app/invite); `app/founder/growth.py` (funnel vs GROWTH_GOAL, Prospect list + stages, Tamil/English drafts
  opened as wa.me links from the FOUNDER's own phone, never sent by BizSaathi; Monday 9 am IST report from tick);
  /admin/growth (+ /admin/prospects, /admin/growth/qr standee QR with source + tag)
  Partner program `app/founder/partners.py`: Partner (code, secret token, commission_paise per shop once, on its
  first payment = Business.first_paid_at set in apply_event), /p/<code> = landing as src=partner&tag=<code>, partner's
  own page /partner/<token> (no login, no-referrer, 4 languages: link, QR, shops + stage, earned/owed), founder
  /admin/partners (add, month payout list, Mark paid = PartnerPayout; founder pays outside the app, never BizSaathi)
  Social autopilot `app/founder/social.py` (BizSaathi's OWN Facebook Page + Instagram, env META_PAGE_ID/
  META_PAGE_TOKEN/META_IG_ID): SocialPost (no business_id; token = public /s/<token>.png|mp4 once approved) +
  SocialStat (followers a day). tick -> run() (only after the founder starts it or the Page is set): plan() 7 days
  ahead, 1-3 a day (AppState social_per_day) at best_hours() (most views per hour once 3+ posts, else 9/13/19:30
  IST), 2 of 3 Tamil, every 2nd a Reel (media.video of the story poster), THEMES picked by score (views + 10 x
  engagement + 500 x sign-ups; unused topics first, 25% explore, no repeat in 3), festival greeting 1-3 days ahead;
  drafts wait for /admin/social (edit, Approve week, Skip) unless social_auto; social_paused stops posting;
  publish_due() -> promote/social.fb_photo|fb_video|ig_container+ig_status+ig_publish (Reels published once
  FINISHED, next tick; 3 tries); refresh() metrics every 6 h for 30 days + followers; sign-ups = Facebook link
  ?src=facebook&tag=s<id>, Instagram (no links) = last IG post within 48 h. Monday report has social lines.
  Landing page shows Follow links (SOCIAL_INSTAGRAM_URL / FACEBOOK / YOUTUBE, https only)
- `AGENT.md` — charter for the daily product agent (ethics rules, approval gates, PR template)
- `SECURITY.md` — release checklist + open security/DPDP items
- `app/main.py` — FastAPI app, `/health`; routers: webhook, `/pay/{token}`, `/internal/tick`
- `app/config.py` — settings from env (see `.env.example`)
- `app/models.py` — Business (tenant), Contact, LedgerEntry, Bill, PayLink, PaymentPromise, ScheduledJob, MessageLog
- `app/money.py` — all money math (integer paise), amount parsing, Indian formatting
- `app/dates.py` — IST when-phrase parsing ("kal 5", "20 dec", "in 3 days"), quiet hours 21:00–09:00
- `app/engines/credit.py` — contacts (resolve/create, phone normalize), ledger, balance, undo, FIFO ageing, dues
- `app/engines/schedule.py` — jobs table: schedule/cancel/claim (conditional UPDATE)/finish with retries
- `app/engines/leads.py` — enquiries: add, follow-up jobs, won (→ Contact) / lost
- `app/engines/bills.py` — create bill (unpaid → credit entry), render PDF (look from `engines/bill_design.py`); `app/engines/returns.py` — cancel, credit note,
  edit_bill (saved sales bill corrected in place: same number/date, voucher + credit row + stock reversed and posted again)
- `app/payments/upi.py` — upi:// URI, PayLink, `/pay/{token}` page with button + QR
- `app/bot/router.py` — Inbound parsing, record_inbound (idempotent), dispatch: customer buttons → owner → customer → onboarding
- `app/bot/onboarding.py` — 3 questions (type list, name, city) → 14-day trial
- `app/bot/commands.py` — owner text → Cmd dataclasses (pure, no DB). Add new commands here + HANDLERS in owner.py
- `app/bot/owner.py` — command handlers (`Ctx`), parser first then AI fallback, Yes/No confirmation for
  voice/AI changes (`Business.pending` kind confirm|pick), owner buttons (pick/ok/no/remind/confirm/deny/rate)
- `app/bot/customer.py` — `paid:`/`later:`/`promise:` buttons, STOP / START REMINDERS
- `app/bot/actions.py` — send_payment_reminder (consent, UPI, balance, quiet-hours checks)
- `app/billing/plans.py` — PLANS, UsageCounter per IST month; `consume()` before every reminder/bill to a customer;
  `access()` full | grace (3 days) | read_only (nothing sent to customers, records still viewable)
- `app/billing/provider.py` — RazorpayProvider (subscriptions + payment links, webhook HMAC); DryRunProvider without keys
- `app/billing/service.py` — start_plan / start_topup / apply_event (webhook -> Business.plan, paid_until, extras);
  `app/billing/webhook.py` — POST /webhooks/razorpay (signed, each event id once via BillingEvent)
- `app/billing/costs.py` — month cost estimate per business (WhatsApp by category, AI metered, voice) vs revenue
- `app/founder/console.py` — FOUNDER_WA_ID commands (router checks first; non-commands fall through): approvals,
  approve/reject, tickets/ticket/reply/close, pause/resume (kill switch, enforced in Outbox._send + plans.consume), brief.
  Approvals come from support tickets (refund/discount/partner/billing). `app/founder/brief.py` — 9 am IST brief, MRR
- `app/bot/tick.py` — run due jobs, trial/plan nudges (10 am–8 pm, once a day), 8 pm daily summary
- `app/bot/outbox.py` — ALL outbound goes here: logging, 24 h window check, templates, notify_owner fallback
- `app/bot/templates.py` + `TEMPLATES.md` — Meta templates per language (fixed text); `app/bot/packs.py` — packs + help per language
- `app/i18n.py` — script detection (hi/ta/te), Indic digits, `tr(key, lang)`; `app/bot/strings.py` — ALL bot texts, 4 languages
- `app/scripts/ai_eval.py` — model accuracy/cost check on labelled owner messages (cases must be parser-proof)
- `app/ai/claude.py` — ClaudeAI: `interpret()` (structured output intent) and `support()` (tool loop); `get_ai()`
- `app/ai/intent.py` — AI intent -> Cmd, re-parsing amounts/dates with our own code (AI never computes them)
- `app/ai/stt.py` — Sarvam speech-to-text; `get_stt()`
- `app/engines/gst_lookup.py` — GSTIN -> state/PAN (free) + registry name/address/status (Cashfree, cached in GstinRecord)
- `app/engines/gst.py` — GST maths (paise, half-up): GSTIN checksum, STATES, rates in basis points, line % / ₹
  discounts + bill discount (largest remainder), CGST+SGST or IGST, round-off, FY + invoice numbers, amount in words.
  `bills.create_invoice` + `render_gst_pdf` (Rule 46 fields, HSN summary) use it when the shop has a GSTIN or a line has
  a discount. `Item` = product master (HSN/unit/GST/rate) that fills lines; `app/web/billform.py` parses the bill form
- `app/engines/books.py` — double-entry books: GROUPS (Indian chart), SYSTEM_ACCOUNTS (cash/bank/sales/purchase/
  GST in+out/round off/opening...), `post()` (refuses unbalanced/zero/foreign-account lines; number SAL/26-27/0001 per
  type per FY), `cancel()` = reversal voucher, balances/ledger/trial_balance. `enable()` switches a business on
  (Business.books_from; credit-book balances -> one opening voucher). Hooks keep books in step: credit.add_entry ->
  on_entry (credit = Dr party/Cr Sales, payment = Dr Cash|Bank (`via=`)/Cr party), bills.create_* -> on_bill (Dr party
  or Cash, Cr Sales taxable + output GST + round off), credit.undo_last -> on_undo (cancels the mirrored voucher).
  `app/web/books.py` — /app/books (owner only): enable, chart + add ledger, ledger, day book, trial balance, manual
  receipt/payment/contra/journal (party ledgers excluded: customer money goes via the customer page), cancel
- `app/web/catalog.py` — /app/items (owner edits, staff views), customer GST details; `app/web/imports.py` — move-in
  upload -> preview (ImportBatch) -> apply; `app/engines/importer.py` — Tally XML (defusedxml) + Excel/CSV synonyms
  (Vyapar/Zoho/Busy/Marg/Khatabook), matching GSTIN > mobile > name, opening balance once (note OPENING_NOTE)
- `app/ai/bill_photo.py` — any document (image/PDF/xlsx/docx/csv/text, type from bytes, zip-bomb guard) -> Draft
  (kinds sales|order|purchase|card; party = name/company/phone/email/gstin/address; lines with HSN/GST/discount).
  Visiting card -> CardContact (never consent); web /app/customers/scan. Earlier notes: bill photo -> Draft (AI copies kind/party/lines/written total; code parses + adds up;
  total_differs/skipped warnings). WhatsApp: owner._bill_photo -> same Yes/No as a typed bill (caption = name);
  web: /app/bills/photo -> prefilled New bill form; kinds purchase|purchase_return (supplier documents addressed to
  the shop's own GSTIN/name) -> the purchase form instead (owner only); sales_return refused (customer credit notes not built)
- `app/engines/doc_reader.py` — NO-AI reader for digital documents (CSV/Excel/Word/text PDF via pypdf layout text):
  header columns or qty x rate = amount lines -> same dict shape as the AI. `bill_photo.read()` tries it first
  (free, unlimited); photos/scanned PDFs go to AI only if allowed, each one = 1 `doc_ai` use (plan allowance per month:
  trial 50, basic 10, pro 50, clinic 25). Results: free | ai | needs_ai | ai_limit | failed
  AI reading: ClaudeAI.read_bill uses AI_DOC_MODEL (Haiku 5.5) and re-reads with AI_DOC_RETRY_MODEL (Sonnet 5.5) when
  bill_photo.doubtful() (no lines, skipped lines, total differs, card without name/phone); bill_photo.better() picks.
- `app/engines/purchases.py` — supplier bills: `Supplier` (own table, NOT a Contact: suppliers never get customer
  messages; ledger under Sundry Creditors via account_id), `PurchaseBill` (kind purchase|return, supplier doc_no unique
  per supplier+kind, lines + totals from gst.compute, written_paise = printed total). work_out(): IGST when supplier
  GSTIN state != ours; printed total within ₹1 = round-off, else `mismatch` (web asks the owner to tick before saving).
  record() -> purchase voucher (Dr Purchase + Input GST [+ Round Off], Cr Supplier) or debit_note (reverse); pay()
  -> payment voucher (Dr Supplier, Cr Cash|Bank); cancel() = books.cancel + doc_no renamed "~x<id>" so it can be
  re-entered. Needs books on. `app/web/purchases.py` — /app/purchases (list, upload, new, save, view, cancel),
  /app/suppliers (owed, ledger, pay). Manual vouchers can't use supplier ledgers. WhatsApp supplier bills -> link to
  the web upload. doc_reader `_from_blocks` reads ERP layouts (headings over 4 rows, item over 3 rows, multi-page);
  test documents are made up in tests/supplier_doc.py (never commit real supplier bills: the repo is public)
  Per-supplier learning: `app/engines/doc_layout.py` learn()/apply() = column positions relative to the qty+rate row,
  learned on Save from the corrected lines (kept only if it reads the same document back), stored in Supplier.layout
  and tried first via doc_reader.read(layout_for=); SupplierItem = supplier code/description -> owner's name, HSN,
  unit, GST (purchases.remember/known_items); ReadDoc keeps the text between upload and Save (purged after 2 days).
  A supplier bill whose lines can't be read still opens the form (supplier/no/date filled) so the owner types once
- `app/engines/wanted.py` — wanted list: WantedItem (customer requests: item, qty, who asked + phone, note; open ->
  ordered -> arrived -> done, or dropped) + low-stock items not already listed (suggest refill to 2x reorder level);
  order_lines/share_text = merged list for the supplier (wa.me share). purchases.record marks matching names arrived,
  purchases.cancel puts them back to ordered. `app/web/wanted.py` — /app/wanted (owner + staff, no money shown)
  Order lists `app/engines/orderlists.py` (OrderList: supplier_id | typed supplier_name | neither = general list for
  any supplier; several per supplier; lines JSON {name, qty, unit, item_id, wanted_ids, made}) made from the wanted
  list (picks(): open requests + low stock, `on` = other lists holding it) or typed; mark_ordered = requests -> ordered,
  other lines get an ordered WantedItem (made) so the purchase bill marks them arrived; unmark/delete undo exactly that.
  `app/web/orderlists.py` /app/wanted/lists (new, view, edit, line, pick, lines, ordered, unorder, delete, .pdf A4)
- `app/engines/ocr.py` — free OCR of bill photos (RapidOCR = PaddleOCR models on ONNX Runtime, bundled, Apache 2.0):
  words -> layout() (undo tilt, rows, columns) -> doc_reader. bill_photo.read_photo_free() runs before any AI and is
  used only if bill_photo.trusted() (lines add up to the written total; GST totals within ₹1). One photo at a time
  (lock), ~400 MB, 2-3 s. OCR_ENABLED (tests set it false; tests/test_ocr.py turns it on). Not for visiting cards.
- `app/engines/places.py` — where stock is kept: ShopPlace (name, note, photo = MediaAsset kind photo) + Item.place_id
  (one place per item); match_seen() = labels read from photos -> items (matching.key / similar / all words inside;
  sure ones pre-ticked), find() = "where is X" (words any order, translit sound match), no AI. `app/ai/shelf.py` —
  ClaudeAI.see_items(): rack photos / video frames (or one product photo) -> labels on AI_DOC_MODEL (Haiku), item list
  sent so the AI can name the item; 1 doc_ai unit per read. `app/web/places.py` — /app/places (owner + staff: add,
  photos -> tick list -> Save, add by name, Not here, delete), /app/places/photo/{token}, /app/find?q= and
  /app/find/photo. app.js cuts 6 JPEG frames from a video in the browser (input data-video-frames). Voice: "where is
  X" / "X kahan hai" / "X எங்கே" / "X ఎక్కడ" -> /app/find (engines/voice.py kind `where`)
- `app/engines/item_search.py` — find items by typed/said words (pure): exact, typed start, short forms both ways
  ("stblzr"/"stab" ~ "stabilizer", "ckt brkr"), translit sound skeletons (स्टेबलाइजर, "stabiliser"), 1-2 letter typos;
  sizes match only the same number; brand/category words count only whole or typed-start. Index of the shop's word
  vocabulary cached per process while the item rows are unchanged (~2 ms a search on 10k items). GET /app/items/find
  (`web/catalog.py`, ?for=sale|purchase|name) = the best 10 with what a line needs (lines.form_items: batches, photo,
  units, last cost for those items only); app.js `input[data-find]` shows them under the field. Bill/purchase forms
  carry only the items already on their lines (lines.on_lines), never the whole list. Voice: spoken.match_item falls
  back to item_search.best (one clear item only); several fit -> Line.maybe -> "Which item is it?" chips (rows_view
  `picks`). `app/scripts/seed_items.py <business_id> [n]` fills a test shop with n items (dealer-like, short forms)
- `app/engines/yearend.py` — FY summary, close (lock = Business.books_closed_upto) / reopen; `stockadjust.py` — stock
  written off / found (StockCount kind adjust); `repricing.py` — bulk price changes + undo (PriceChange); web
  /app/books/year-end, /app/stock/adjust (`web/stock_count.py`), /app/prices (`web/prices.py`)
- `app/engines/item_images.py` — item pictures from the web by name (job `item_images` after a purchase; see State
  2026-12-16); price batches live in `engines/stock.py` (StockBatch, lots(), lots_for_sale(), set_batch_prices())
- `app/web/card.py` — digital visiting card: owner /app/card (switch on, public phone, tagline, hours, Maps link; QR
  SVG/PNG, poster, share); public /card/{code} (Business.code) -> "How can we help you?" (price | order | callback |
  visit | other) -> questions -> Lead(source=card) + owner alert (strings `card_new_lead`) -> wa.me to the shop with the
  request typed (orders -> Business.card_order_phone if set, else card_phone; /card/{code}/wa/order|follow = WhatsApp
  QR redirect, qr.png?to=order|follow; card_phone_calls / card_order_calls = WhatsApp & calls vs WhatsApp only: Call
  buttons and vCard VOICE only for numbers that take calls). No session on the public form: signed form token + honeypot + per-IP/per-shop limits. 404 unless card_on
- `app/agent/` — shop assistant (/app/assistant, `app/web/assistant.py`; ✨ in the header + box on Home, only when
  AI_ENABLED): `assistant.ask()` (channel-free: question -> Answer(text, proposals); later WhatsApp chat / scheduled
  checks / shop memory call it too) runs ClaudeAI.agent() (AI_AGENT_MODEL, Haiku 5.5, effort low, manual tool loop
  shared with support via ClaudeAI.tool_loop). `tools.py` Toolbox: read-only tools (find_items, customer_balance,
  top_dues; owner: sales_summary, low_stock, supplier_balance) answer; draft_* tools (sales bill, ledger entry,
  payment reminder; owner: purchase bill, price change) only add a Proposal after parsing the said numbers in code
  (line_total / qty for "3 for 41,536"). Cards post to the normal endpoints (entry, remind) or open the normal form
  filled in (/app/assistant/open -> bill_photo.to_draft -> sales/purchase form); price via /app/assistant/price
  (owner). Staff: owner tools not offered and refused. 1 `ai` unit per question. /app/voice falls back to the
  assistant when its parser doesn't understand (and AI is on). Help article 18
- `app/support/agent.py` — support agent: help library in system prompt, tools scoped to the business, tickets,
  ratings; `app/support/help/*.md` — help library (add articles here)
- `app/whatsapp/` — client (dry-run without token), signature check, webhook
- Voice control (web): 🎤 in base.html header -> app.js Web Speech API (en-IN/hi-IN/ta-IN/te-IN, choice in
  localStorage) -> POST /app/voice (`app/web/voice.py`). `app/engines/voice.py` (pure) = page names / search words in
  4 languages, else `commands.parse`; `app/engines/spoken.py` (pure) = a spoken list of goods -> lines (item list
  names, qty/unit, rate only when said). web/voice.plan(): page/search -> purchase word -> bill word -> goods (checked
  BEFORE any customer lookup unless a money word like udhaar/paid is said) -> ledger. POST /app/voice/understand =
  JSON of the plan (no AI, nothing saved) shown in the 🎤 panel before Yes. Never saves: Ledger -> confirm screen posting the normal entry form, Bill ->
  prefilled New bill form, name not sure -> pick list. `app/translit.py` = cross-script name skeletons ("रमेश" ~
  "Ramesh") used only to SUGGEST customers. Permissions-Policy allows microphone=(self) and camera=(self).
  AI fallback (web/voice._ai_draft): a purchase word (voice.purchase_said: purchase/bought/kharida/खरीदा/வாங்கினேன்/
  కొన్నాను) or a spoken bill our parser can't read (no price, Unknown with digits) -> ClaudeAI.read_bill(
  bill_photo.spoken(text, item names)) = SPOKEN_SYSTEM prompt, same Draft shape -> purchase form (owner) or New bill
  form; 1 `ai` unit; to_draft(rate_later=True) keeps lines without a rate; lines.fill_from_items takes missing rates
  (sale price / purchase rate), HSN, unit, GST from the item list (exact name or same matching key, name unchanged)
- Camera drafts: bill_photo.html "Live camera" (getUserMedia, Capture -> frame) and "Record a video" (6 frames taken
  in the browser, never the video itself) -> photo input pages + hidden source=video -> Content.source "video" (no
  OCR: frames repeat lines; VIDEO_NOTE prompt "read each thing ONCE") + Content.hints = item names; AI kind "goods" =
  products seen, no document (rates from the item list). 1 doc_ai unit for all frames. Only shown when AI is on

## Invariants (never break)
1. Money is integer paise, computed only in plain code (`money.py`, `engines/`). AI never calculates amounts.
2. Every row of customer data carries `business_id`; every query filters by it. Button handlers check ownership.
3. Customers get messages only if `Contact.can_message` (number + opt-in + not opted out), via approved
   templates; free-form only inside the 24 h window (`Outbox.in_window`). Customer messages respect quiet hours.
4. Ledger is append-only; corrections are reversal rows (`undo`). Never update/delete ledger rows.
5. Agents never: send money, issue refunds, give medical diagnoses, or investment/loan/tax-filing advice.
6. Webhook POSTs need a valid signature (when `WA_APP_SECRET` set); `/internal/tick` needs `TICK_TOKEN`.
7. Inbound handling is idempotent on WhatsApp message id; scheduled jobs are claimed atomically.
8. Fixed customer-facing text comes from templates, not live AI translation. Secrets only from env (encrypted host env vars).
9. AI only runs when the deterministic parser fails, or for support questions. Anything from AI or a voice note
   that changes data is shown back and needs the owner's Yes. Customer messages never go to AI.
10. All bot text lives in `app/bot/strings.py` with en/hi/ta/te; add every new message in all four languages.
    (Exception: the founder console is English-only; whatever it sends on to an owner comes from strings.py.)
11. Support agent tools only read/act on the asking business; refunds/billing/complaints go to the founder as tickets.

## State (update at the end of each work session)
- 2026-12-10: Week 1 scaffold committed.
- 2026-12-10: Weeks 2–3 built: onboarding, credit engine, schedule engine, UPI pay links, promises, bills PDF,
  retail pack, daily summary, simulator. 70 tests pass. Commands are deterministic (English + Hinglish keywords).
- 2026-12-10: Week 4 built: Hindi/Tamil/Telugu (script detection, translated catalog + templates + help),
  voice notes via Sarvam with confirmation, AI fallback interpreter, support agent (help library, tools, tickets,
  founder alerts, ratings), failed-delivery alerts. 99 tests pass. AI not yet tried live (no credentials on dev machine).
- 2026-12-10: Weeks 5–6 item 1 done (plan limits, `plan` command, 80%/100% notices). 108 tests pass.
- 2026-12-11: Item 2 done (Razorpay UPI Autopay billing behind a provider interface, `upgrade`/`pay`/`buy 100`,
  trial nudges day 11/13/14, grace + read-only). Ledger rows/bills now take the request time (`at=`). 117 tests pass.
- 2026-12-11: Item 3 done (founder console + approvals + kill switch + daily brief). 124 tests pass.
- 2026-12-11: Item 4 done: wholesale pack live (`order` = bill held over credit limit via pending confirm with
  approved=True; `pricelist:` keeps line breaks; `send pricelist` = MARKETING template `price_list`, 1 broadcast
  unit PER RECIPIENT, confirm first, refused in quiet hours). 132 tests pass. New template needs Meta approval.
- 2026-12-11: Item 5 done: leads (`app/engines/leads.py`, job kind lead_followup, default follow-up tomorrow 10 am;
  `won` reuses a customer with the same number). Lead commands are in owner.NOT_A_CUSTOMER (no customer lookup).
  136 tests pass.
- 2026-12-11: Item 6 done: SECURITY.md (open items marked [ ]), per-sender rate limit, AI+voice cap 100/month,
  masked phone numbers in logs, pay links expire after 30 days, pip upgraded in CI/Docker. 141 tests pass.
  WEEKS 5–6 COMPLETE.
- 2026-12-11: Weeks 7–8 item 1 done (limits v2 in plans.PLANS incl. `ai` field; TOPUPS; `buy offers`). 142 tests.
- 2026-12-11: Item 2 done: `app/bot/pricelist.py` (PRICE <code> handled in router before owner routing; buttons
  plsub/plno = customer's own opt-in), `app/shop_page.py` (/shop/{code} QR page), Inbound.profile_name from webhook
  contacts. 147 tests.
- 2026-12-11: Item 3 done: interpret on AI_INTERPRET_MODEL (Haiku 5.5, no `fallbacks`), support on AI_MODEL (Opus);
  every call metered into UsageCounter kind `ai_cost` (1/100 paise). `app/scripts/ai_eval.py` NOT RUN LIVE yet (no
  credentials): run it before launch; if Haiku fails, set AI_INTERPRET_MODEL=claude-opus-5-5 and lower `ai` limits.
  The eval cases exposed parser bugs, fixed: "2 hazaar"/"5 sau" amounts, phone numbers read as amounts, "aaye/mile" =
  payment, names swallowing words (name stops at first keyword; aaj/waale/likho are filler), two amounts or an
  unreadable command word -> Unknown (never guess money), "X ka number <phone>" -> AddContact, unknown name that
  starts with a known customer's name -> pick buttons. 165 tests.
- 2026-12-11: Item 4 done: `app/billing/costs.py` (MessageLog.category per outbound message; rates WA_PAISE,
  VOICE_PAISE are estimates), brief line "est. cost / revenue" + who costs more than they pay, founder `cost <id>`.
- 2026-12-11: Item 5 done: Alembic (`alembic.ini`, `migrations/`, baseline 20261211_c8214c75ce35; init_db only
  create_all on SQLite; Dockerfile runs migrations first), daily purge of message text > 180 days, simulator run
  (found + fixed: "Sugar 50kg 2100" became a customer -> names with digits are refused). 169 tests pass.
  WEEKS 7–8 COMPLETE. Next plan not written: ask the user (see "Open before launch" below).
- 2026-12-11: AI interpreter knows order/add_lead/leads/follow/won/lost/pricelist/plan (voice orders are confirmed,
  then the credit-limit hold still applies). Ledger parse refuses text containing order/bill/lead/limit words.
  177 tests pass.
- 2026-12-11: Repo on GitHub (Narendrababut/BizSaathi, private, branch main). AGENT.md charter added. Daily cloud
  agent "BizSaathi product agent" (trig_01XKjiGKAf1Tq21YbbhBNvSk, 6 am IST, Sonnet 5.5) opens one agent/* PR a day;
  founder approves by merging (staging) and Actions -> Deploy -> Run workflow (production). Never merges/deploys itself.
- 2026-12-11: Agent PR: `overdue` command (Cmd Overdue, owner._overdue): top 5 customers owing longest (> 30 days, FIFO
  oldest unpaid), words in commands.OVERDUE_WORDS, strings overdue_*, help line in 4 languages. Not in the AI interpreter.
- 2026-12-11: PRIMARY GOAL set by founder: more business + more leads for shop owners (bot and app).
  Built web app items 1–6 and Promote 1–3 in one session (daily agent paused meanwhile). Web: plain HTML forms, no
  JS framework (only app.js for confirm + service worker), CSP without inline scripts, signed flash messages, CSRF on
  every POST, sessions as keyed hashes, login codes via AUTHENTICATION template `login_code`. Promote: offer code
  `OFFER <6 digits>` -> reply + Lead(source=promo, promotion_id) + owner alert + opt-in buttons; MARKETING template
  `promo_offer` with poster image header, 1 broadcast unit per recipient. Media stored in DB (MediaAsset; move to
  Cloud Storage when volume grows). Video silent (add licence-free music later). Hardening: SECURITY.md web section +
  endpoint table, rate-limit IP = last X-Forwarded-For hop, aria-labels, pages < 100 KB, login alerts to the owner.
  200 tests pass. Left: Promote item 4 (Boost: needs founder decision + legal check). Daily agent PAUSED.
- 2026-12-11: Growth automations (founder asked for all nine): win-back audience on offers, usual-order nudges
  (template reorder_nudge), thank-you + review (thanks_review, opt-in setting + review link), festival drafts,
  referral share links (keyed-hash ref code, Lead.referred_by), 2-hour enquiry reply nudge + "going cold",
  escalating auto reminders (payment_reminder_firm; Settings switch, off by default), Today's top actions on the
  dashboard, Sunday weekly summary. Migration 4aa5c8ee1e7b. 3 new templates need Meta approval. Help article 13.
- 2026-12-11: SCOPE FREEZE by founder: stay a WhatsApp business assistant; next is the pilot plan above.
- 2026-12-11: Hosting moved to DigitalOcean (founder already uses it): .do/ specs + README, built-in ticker
  (app/ticker.py), DATABASE_URL driver fix, CLIENT_IP_HEADER=do-connecting-ip, deploy.yml = promote workflow.
- 2026-12-11: Daily agent turned back ON (6 am IST), under the scope freeze: fixes, polish, pilot report only.
- 2026-12-11: STAGING LIVE on DigitalOcean (https://whale-app-3nqe2.ondigitalocean.app): /health, /login, Postgres OK;
  WEB_SECRET/FOUNDER_WA_ID/FOUNDER_PIN_HASH set as encrypted env vars. No WhatsApp keys yet (dry-run: login codes in
  Runtime Logs). Next for founder: restrict DB trusted sources, Meta verification + number, production app.
- 2026-12-12: NEW DIRECTION by founder: Business OS plan (below) replaces the scope freeze. Daily agent PAUSED.
- 2026-12-12: Business OS item 1 done: web accounts (User, OtpCode, LoginFailure; Business.owner_user_id,
  StaffUser.user_id, WebSession.user_id; migration 2f7ce97b6cb8). Login = mobile/email + password, SMS/email codes,
  Google; WhatsApp code login removed (template login_code no longer used). WhatsApp-started shops get their web
  account via "Forgot password?" with the same mobile. Not tried live: MSG91, SMTP, Google. 237 tests pass.
- 2026-12-12: Bill from photo (founder request): WhatsApp image + web upload, sales bills only; supplier bills
  recognised and refused until purchases/stock exist (then item 8 posts them as draft purchases). Uses AI_MODEL
  (vision), 1 AI unit per photo. NOT TRIED LIVE (no Claude credentials here): run on real bill photos before launch.
  246 tests pass.
- 2026-12-12: Founder request "any document + GST invoice + visiting cards + discounts + migration" done: GST engine,
  tax invoices (when the shop has a GSTIN), items master, buyer details, line/bill discounts, document reader for
  PDF/Excel/Word/CSV/images on WhatsApp and web, visiting-card scan, import from Tally XML / Excel / CSV (customers,
  dues, items). Migrations 63267fbc8d75, a4e9dee0affb. 272 tests pass. NOT TRIED LIVE: AI reading, real Tally exports
  (test with a founder-supplied export), GST PDF needs CA review. Not done: invoice history import, purchase bills,
  HEIC photos, state abbreviations ("KA") in imports.
- 2026-12-12: Books core (items 2+3 accounting half): Account/Voucher/VoucherLine (BigInteger paise), engines/books.py,
  web /app/books, Contact.party_type + credit_days, Item.reorder_level (columns only, no UI yet). Migration
  634bfc7f1427. 288 tests pass. Next: purchase vouchers + suppliers UI, credit/debit notes, sales voucher for
  invoices cancelled, then item 4 (stock moves from vouchers). Group names are English accounting terms on purpose.
- 2026-12-12: MOBILE APP decision by founder: stay a PWA (no Play Store / native app), Android first. Built:
  richer manifest (id, maskable icon, long-press shortcuts, share_target), "Install BizSaathi app" button (More page),
  camera button + in-browser photo shrink (>1.5 MB -> 2000 px JPEG) on bill/card/promote uploads, Share buttons
  (price list + offer links via the Android share sheet; posters/videos shared as files to WhatsApp Status), share-in
  (BizSaathi in Android's share sheet: file -> bill / customer / import forms), phone alerts via Web Push for every
  owner alert (PushSubscription tied to the owner's WebSession; migration 3ff12846a941). 312 tests pass. Checked in
  headless Chromium (Pixel 7): share-in -> import works, no CSP/console errors. NOT TRIED LIVE: push delivery on a real
  phone (this sandbox can't reach Google's push registration) and the install prompt: test on staging with Chrome on
  Android after setting VAPID_PUBLIC_KEY/VAPID_PRIVATE_KEY.
- 2026-12-12: Founder: bill upload must work without AI. doc_reader.py reads digital documents free; upload form always
  shown on web; WhatsApp PDFs/Excel work with AI_ENABLED=false; photos need AI with a monthly `doc_ai` allowance per
  plan. pypdf added. 327 tests pass. Also fixed qty "1E+1" on invoices (gst.qty_text) and support contact card
  (SUPPORT_EMAIL/SUPPORT_PHONE env). Known: Devanagari name doesn't match a Latin-script customer (duplicate made).
- 2026-12-12: Bill photos cost ~40x less: Haiku 5.5 first (~₹0.15/photo), Sonnet 5.5 re-read only when the answer looks
  wrong (~₹2-3); one doc_ai unit either way, both reads metered. NOT TRIED LIVE: compare Haiku vs Sonnet on real bills.
- 2026-12-12: Free OCR step for bill photos (rapidocr + onnxruntime, +~280 MB image). Synthetic printed bills read
  5/5 even tilted/dim; Tesseract was tried and rejected (0/5 on a hard photo). NOT TRIED: real phone photos,
  handwriting (expected to go to AI), Hindi/Tamil/Telugu text (needs other OCR models), memory on the 1 GB instance.
- 2026-12-12: Purchase bills (founder request after real supplier PDFs failed): doc_reader reads multi-row multi-page
  ERP invoices/credit notes (headings over rows, items over 3 rows, discounts, doc no/date/original invoice), detects
  "addressed to us" by own GSTIN/name, purchase form -> purchase / debit-note vouchers with input GST, suppliers +
  payments + cancel. Migration 223b69b09fd9. 360 tests pass. Checked on the founder's two real supplier PDFs locally
  (exact totals); those files are NOT in the repo. Not yet: stock from purchases (item 4), purchase returns linked to
  the original bill's lines, TDS, purchase register report/GSTR-2B match.
- 2026-12-12: Supplier bills in any layout (founder: a Godrej invoice wasn't understood): supplier's product code per
  line (form column, stored in PurchaseBill.lines[].code, AI schema `code`), readers for rows without serial numbers
  and SAP 10/20/30 numbering, "recipient" as a buyer label, Purchases upload always treated as a purchase, layout
  learning + supplier item names (see file map). Migration c9b991ca7493. Not checked on the real Godrej PDF yet.
- 2026-12-12: Workflow review fixes, PR A (founder: "develop all"; GST is optional): Business.gst_scheme
  unregistered|regular|composition (gst.scheme_of: None = regular if GSTIN), asked at setup + Settings (regular and
  composition need a GSTIN). Regular = tax invoice ("Tax payable on reverse charge: No" line); composition = numbered
  BILL OF SUPPLY without GST (Bill.doc_kind); unregistered = plain bill. Input GST is credit only for a regular dealer
  buying from a supplier with a GSTIN (gst.claims_itc), else it is cost (PurchaseBill.itc False, Dr Purchase incl.
  GST). Web bill form refuses B2B lines without HSN and unregistered-buyer bills > Rs 50,000 without address
  (gst.invoice_problem). Migration 57b40b1e0894. Next PRs: sales cancel/credit notes, payment mode + bill date, GST
  reports + export, MRP-inclusive + Unicode PDF font, Home/undo, opening balances + stock, P&L/BS.
- 2026-12-12: Workflow fixes item B: sales bill cancel + credit notes (engines/returns.py, CreditNote table, Bill.
  cancelled_at/cancel_reason; migration 1f09c3ebca92). Cancel = sales voucher reversed + reversal row on the bill's
  credit entry, number kept; refused once a credit note exists. Credit note CN/26-27/0001 per FY from the bill's lines
  (qty back per line, never more than billed minus earlier returns; last return of a line takes the rest of its
  discount so full returns are exact), voucher credit_note (Dr Sales + Output GST, Cr customer or Cash if refunded),
  credit-book kind `return` (not counted as collected, not undoable). Undo of a bill's credit marks the bill cancelled.
  Web /app/bills/{id} (view, Return items, Cancel), /app/credit-notes/{id}.pdf.
- 2026-12-12: Workflow fixes item C: payment mode on bills (Bill.paid_via cash|upi|bank; UPI/bank -> Bank ledger via
  bills.books_via) and part-payment at billing (Bill.paid_now_paise = a payment row right after the bill's credit);
  customer-page payments take a mode; bill date field (bills.date_problem: not ahead, not before the 1st of last month;
  bill_time = noon IST). Migration be438ebb4911.
- 2026-12-12: Workflow fixes item D: `app/engines/gst_reports.py` (read-only): sales + purchase registers, GSTR-1
  (b2b, b2cl > Rs 1 lakh inter-state, b2cs by POS+rate with B2C credit notes netted, cdnr/cdnur, nil, HSN split
  B2B/B2C, docs incl. cancelled), GSTR-3B (3.1a, 3.1c, 4A5 ITC only itc=True purchases, 4D not claimed, net per head
  before set-off), composition turnover (CMP-08). Web /app/gst?month= (owner) + /app/gst/{month}.xlsx|json; export.csv
  now has bills, credit notes, purchases. BizSaathi never files returns. CA review needed.
- 2026-12-12: Workflow fixes item E: MRP-style prices (LineIn.incl: GST backed out of the typed price, customer pays
  exactly it; Business.prices_incl_gst default for the bill form checkbox + WhatsApp bills; migration 30158377d456).
  Bill/credit-note PDFs use bundled Noto fonts + HarfBuzz shaping (uharfbuzz dep): ₹ sign and hi/ta/te names print;
  bold = static instance of the variable font made once per process in the temp dir (~3-5 s first PDF).
- 2026-12-12: Workflow fixes item F: Home has New bill first, sales today/month (bills not cancelled less credit
  notes), money in = payment rows + bills paid in full; walk-in bills (contact_id=walkin -> shared contact
  credit.CASH_SALE, must be paid, buyer details stay on the bill); Undo on a customer page = credit.undo_last(contact=)
  with credit.undoable() preview ("Undo: cement ₹500"). Global /app/undo kept.
- 2026-12-12: Workflow fixes item G: stock (engines/stock.py, StockMove table, migration ecbef8135409): moves only from
  bills, credit notes, purchases, supplier credit notes and their cancels/undo, for lines whose name matches an active
  Item (case ignored); opening = Item.opening_stock at purchase rate; weighted average cost (purchase cost incl. GST
  when no ITC); reorder level in the item form -> low-stock count on Home and /app/stock (+ item ledger
  /app/stock/{id}). Opening balances page /app/books/opening: cash, bank (negative = overdrawn), opening stock value
  (system ledger "stock"), up to 5 supplier dues (purchases.opening_due); each account at most once (has_opening).
- 2026-12-12: Workflow fixes item H: `app/engines/reports.py` (read-only): P&L (periodic stock: closing stock =
  stock.py valuation, opening = Stock-in-Hand ledger or valuation the day before), balance sheet (closing stock
  replaces the stock ledger, debtors/creditors one line each, profit since books started; balances by construction),
  cash/bank book with running balance, supplier ageing FIFO (0-30/31-60/61-90/90+). Web /app/books/pnl,
  /balance-sheet, /cashbook?acc=cash|bank, ageing on /app/suppliers; GST shops see "make a bill instead" under udhaar.
  423 tests pass. Not yet: year-end close + carry forward, receivables ageing by bill, report export. CA review needed.
- 2026-12-12: Founder decisions: (1) an expired plan (read_only) keeps billing, credit book, purchases and books
  working; only messages to customers stop (that was already how plans.consume worked; help article 09 now says so,
  test_read_only_still_bills_and_keeps_books). (2) New shops start with the books on (books.start_for_new_shop from
  WhatsApp onboarding and web create_business); existing shops still switch on from /app/books. 424 tests pass.
- 2026-12-13: Bill upload page + stock (founder: column widths unclear, how do purchase/sales bills move stock):
  purchase + sales line tables use fixed column widths (`.lines` colgroup, item name widest, min 760 px, scroll on
  phones, page up to 1040 px wide on desktop via `.wideform`), supplier fields in two columns, item-name datalist and a
  "in stock list / new item" tag per read line. Purchase form tick `add_items` (on by default): stock.add_new_items()
  makes Items from new product lines before record(), so the purchase counts in stock. Bill and purchase pages show
  stock.effect(): what the document moved, on hand now, and line names that moved nothing (not in the item list).
  Fixed a date-dependent test: credit.create_contact(at=) takes the message time (owner.py passes x.now).
- 2026-12-13: Wanted list (founder request): engines/wanted.py + /app/wanted (More page, Home count, Stock link),
  WantedItem table (migration 56afe4b320f5). Telling the customer = wa.me link from the owner's own phone (BizSaathi
  sends nothing). Not yet: WhatsApp command / voice to add to the list, supplier per item, purchase order document.
- 2026-12-13: Digital visiting card (founder request): /app/card + public /card/{code} with QR, guided questions per
  need, enquiry + owner alert, vCard, poster, 4 languages. Migration e8fbe3e44977. Help article 16. Not tried on a
  real phone yet.
- 2026-12-13: Voice control in the web app (founder request): mic on every page, navigate / search / udhaar + payment
  (confirm screen) / statement / bill (prefilled form) in en/hi/ta/te, Hindi/Tamil/Telugu names matched to Latin names
  by sound (offered, never guessed). NOT TRIED on a real phone (sandbox has no mic): test Chrome on Android on staging.
  Fixed test_week56::test_trial_nudges_once_a_day (failed when run in the week of 20 Dec: weekly summary + real clock).
- 2026-12-15: Bill entry (founder request): Bill type switch (Sales bill | Purchase bill) on both forms and a Bill type
  select on the upload pages (bill_type=purchase|sales decides the form; a sales pick on a supplier doc is filled as a
  sale with a note). Lines are cards (`_lines.html`, `app/web/lines.py`): qty/rate/discount (+ "Sell at" on
  purchases) first, code/HSN/unit/GST/MRP under "More details"; price per unit after discount shown (server + app.js
  live). `engines/pricing.py`: net per unit, suggested selling price (last sold price / item price, raised by the
  same proportion when cost rises; new item = cost + usual margin (median of items, default 20%), capped at MRP,
  rupee-rounded); saved to Item.price_paise only when the owner saves with the tick on. Item.mrp_paise (optional;
  migration 76dd11e7067e). `engines/matching.py`: same-item keys ("61 KGS" = "61kg", word order, R-22 = R22), close
  names with equal numbers -> form asks "Same as X?" (match<i>) before saving either form; items page refuses a
  same-key duplicate. sw.js cache v3 (cache-first static files).
- 2026-12-15: Supplier bill with 4 discount columns + HSN over two rows read wrong (founder): a layout learned
  from the same supplier's credit note (no discount, HSN not found) won over the general reader. doc_reader._pick:
  general lines win when only they add up to the printed total; else learned lines take empty hsn/discount/gst/
  unit/code from the general ones when qty+rate agree. Lines show per unit before/after GST, discount (₹ and %),
  taxable, CGST/SGST or IGST, line total; "Bill totals" box vs printed total (lines.bill_totals; app.js live).
  Test doc sd.text_invoice_4disc (HEAD_WIDE headings). sw.js cache v4.
- 2026-12-15: More supplier layouts (founder sent 8 bills): doc_reader._from_grid = one-row tables (Vyapar-style
  "Taxable Price/ Unit" + DP list price ignored, Tally serial glued to the code "10GWCS12"/"191735", "82.00 NOS" rate+per
  in one span, short first row under "Sl", headings re-found per page, GST from "CGST @ 9%" / HSN summary); used when
  the older readers don't add up. ₨ / ī rupee signs, "Invoice No." value on the row under the box, month-name dates
  ("3-Dec-26"), plain "Total" = the biggest one (not the HSN summary's tax total), "Party :" = buyer. Several photos =
  pages of one bill (bill_photo.prepare_pages, MAX_PAGES 6; OCR joins pages, AI gets all images in one request = 1
  doc_ai unit; upload input `multiple`, app.js adds camera shots as pages). AI prompt: handwritten rules (amount-only,
  2x220, combined parts, per-kg, skip c/f b/f carried totals). Lines per bill 30 -> 60. Test docs: sd.text_small_invoice,
  sd.text_tally_invoice, sd.estimate_pages (tests/test_bill_formats.py). Real files checked locally, not in the repo.
  NOT TRIED LIVE: AI on the handwritten bill; OCR merges close rows on curved estimate photos (falls to AI, never wrong).
  WhatsApp photos still one bill per photo.
- 2026-12-15: Purchase rate types (founder): form select price_mode excl (before GST) | incl (incl. GST) | mrp (MRP,
  discount on MRP, GST inside; MRP saved from the rate) -> form incl=1 for billform.parse; GST % and MRP now on the line
  (not under More details); "Before discount: ₹x per unit before GST · ₹y with GST" (pricing.base_of). sw.js v6.
- 2026-12-15: Line fields (founder: prices in the wrong fields): Discount % (disc_pct<i>) + Discount ₹ whole line
  (disc_amt<i>) -> lines.merge_disc makes disc<i> (% wins), the other field shows the same discount greyed; rate label
  "Basic rate per piece (before discount and GST)" = bill's "Basic per Item"; purchase lines show "Purchase price per
  piece: ₹x with GST · ₹y before GST" (big); sell suggestion says which cost it used (ITC or not). sw.js v7.
- 2026-12-15: Final purchase rate (founder: "where is the final purchased rate field, how would you calculate margin"):
  purchase lines have an editable cost<i> "Final purchase rate per piece" (after discount; before GST when the GST is
  claimed back, else with GST: pricing.final_rate) next to Sell at, and "Margin ₹x per piece (y% on cost)"
  (pricing.margin_of; GST backed out of a GST-inclusive Sell at). A changed final rate (cost<i> != hidden cost_was<i>)
  sets the line's discount ₹ (rate kept; above the basic rate it becomes the rate): lines.apply_costs ->
  pricing.line_for_cost, live in app.js. Saved as Item.cost_paise + cost_incl_gst by stock._move on every purchase
  (migration 342070361e29); items page shows cost + margin to the owner; usual margin uses cost_paise first. sw.js v8.
- 2026-12-15: Purchase line layout (founder: only six fields on top): item, Qty, GST %, "Purchase rate per piece incl.
  GST" (cost<i> = net.unit_tax; editing it re-works the discount via line_for_cost(cost_incl=True)), "Selling price per
  piece incl. GST" (pricing.shown_sell / stored_sell: shown with GST when the shop charges GST, kept before GST unless
  prices_incl_gst) + "Profit ₹x per piece (y%)" on the cost the shop bears (final_rate), "Total: qty × rate = total".
  Basic rate, discount %/₹, MRP, code, HSN, unit and the workings sit under the collapsed "Rate before discount,
  discount, MRP, HSN". Sales bill lines unchanged. sw.js v9. Then: editable "Line total incl. GST" (ltot<i>, hidden
  ltot_was<i>, "= qty × rate" beside it): a changed total re-works the discount (pricing.line_for_total; wins over a
  changed rate); the Bill totals box adds the lines up live. sw.js v10.
- 2026-12-15: Draft bills from camera or voice (founder): live camera / video frames / goods photos and spoken bills or
  purchases -> prefilled sales or purchase form, missing rates from the item list (see file map: voice + camera
  drafts). Help articles 06 + 07. sw.js v11. NOT TRIED on a real phone or with live AI (sandbox has no camera, mic or
  Claude key): test on staging with Chrome on Android; check Haiku's counting of goods across video frames.
- 2026-12-15: Founder asks: (1) edit a saved purchase bill: /app/purchases/{id}/edit -> the form prefilled (edit_of),
  Save = purchases.edit() = cancel (reversal voucher, stock back, number freed) + record the corrected bill under the
  same number; never pays again; audit purchase_edited. (2) Sell at starts from Item.price_paise (item list) before the
  last bill price, and is not raised automatically; Save asks "Confirm the sale prices" (lines whose price would change
  or new items; confirm_prices=1 saves them, "no" keeps the item list's) before anything is saved. (3) Item.category +
  Item.brand (migration 297de8a46f3e); /app/items grouped by category with filter + search (name/brand/HSN), owner sees
  cost / profit % / stock, edit page /app/items/{id}. Tests: tests/test_purchase_edit_items.py.
- 2026-12-15: Where things are (founder: guide the owner to where stock is kept, from shop video/photos, camera or
  voice): places + item locations, AI tick list from photos or a video (frames cut on the phone), find by name, voice
  (4 languages) and product photo. Migration 154ddb3c6578. Help article 17. sw.js v12. NOT TRIED LIVE: Haiku on real
  rack photos (labels often small or turned: may need closer photos), video frame grab on cheap Android phones. Not
  yet: live camera guidance (point the phone, it says "left rack"), WhatsApp "where is X", godown-wise stock.
- 2026-12-16: Test pass over PRs 18-22 (tests/test_purchase_e2e.py: typed lines with GST/IGST, % and ₹ discounts,
  MRP mode, final purchase rate, profit, edit, cancel). Fixed: editing a bill typed with GST-inclusive/MRP rates showed
  them before GST and lost the MRP (now price_mode incl + rate with GST; discount off the GST-inclusive amount); a %
  discount came back as ₹ (gst.compute keeps line disc_bp, so a changed qty keeps the %); the edit form had no Sell at
  or profit (item list price offered again); a cancelled/edited purchase left Item.cost_paise and pricing.last_costs
  at the cancelled bill's rate (stock._reset_costs, stock.cancelled_ids); items added from an MRP/incl purchase kept
  the GST-inclusive MRP as purchase_paise (now the rate before GST).
- 2026-12-16: Cancel / Back on every form (founder: "only Save purchase is there"): each page below the tabs sets
  `{% set back_to = ... %}` -> header ← Back (base.html); data-entry forms call `cancel()` from `_cancel.html` (link to
  back_to, or `cancel(reset=True)` = Clear for forms on list pages). app.js asks "Discard changes?" (strings unsaved_q)
  on Cancel / Back / leaving when the form was typed in or was shown again after a POST (`data-dirty`: error, filled
  from an upload). Tests: tests/test_cancel_back.py. sw.js v14.
- 2026-12-16: Purchase lines -> item master + price batches (founder): every purchase line becomes/links an Item on
  Save (no add_items tick any more). StockBatch (item + final purchase rate per piece + cost_incl_gst, sell_paise,
  first_on) + StockMove.batch_id (migration 3cfaa380e666): same rate = same batch; sale takes the bill line's
  batch_id (LineIn.batch, form batch<i>; "0" = opening/older stock) else oldest first (unbatched, then batches by
  date; split moves; overflow to the newest); customer returns go back to the bill's batch, supplier returns leave the
  same-rate batch; cancels copy batch_id. Purchase line Sell at -> its batch's sell_paise (stock.set_batch_prices);
  /app/items/{id} shows batches + edits their sale price; sales form "Sell from" select (data-lots on the datalist,
  app.js fills the rate). Item pictures: Item.photo_id/photo_src, engines/item_images.py (Brave Image Search with
  BRAVE_SEARCH_KEY else Openverse; https + public-IP + 4 MB + re-encode guards), job `item_images` queued on purchase
  Save, owner can upload or ask "another picture"; /app/items/photo/{token}. Sale by photo/video: POST /app/bills/snap
  (shelf.see_items + places.match_seen -> New bill form). deps.back keeps #fragments after the message. sw.js v15.
  NOT TRIED LIVE: Openverse/Brave from DigitalOcean, picture quality for Indian hardware names.
- 2026-12-16: Second selling unit (founder: R32 40 kg cylinder bought per cylinder, sold per kg / whole / both; per-kg
  price showed a false 97% loss): `engines/units.py` (guess() from the name's size, of() = Item.alt_unit/alt_per or
  the guess unless alt_unit "-", to_base, per_alt, looks_per_alt, usual() = per kg | whole | both from the shop's last
  300 bills). Item.alt_unit/alt_per/alt_price_paise + StockBatch.sell_alt_paise (migration 2c5ff1d1d712). Purchase
  line: "Selling price per kg" (sella<i>) with profit on cost/per; a per-kg price typed in Sell at moves there
  (purchases._alt_prices_typed, lines.rows_view, app.js looksPerAlt). Sales line: "Sell per" select sunit<i>
  base|alt (default = usual), rate from the batch/item price per unit, bill line unit=alt + per -> stock._move divides
  the qty (LineIn.per). Items/stock pages show "= 100 kg". sw.js v16.
- 2026-12-16: Staging never got PRs 24+: migration 3cfaa380e666 had server_default=sa.text('0') on a Boolean, which
  Postgres refuses (fixed to sa.false(); checked on a local Postgres 16; test_migrations_use_portable_boolean_defaults
  guards it). Containers are sold whole (founder: "Empty Cylinder 61kg MS R22" is per piece, only the gas is per kg):
  units.is_container (words empty/khali/tare/capacity, HSN 7310/7311/7612/7613/3923) stops the guess; purchase line
  tick "Not sold per kg" (noalt<i>) sets Item.alt_unit "-". sw.js v18.
- 2026-12-16: Shop assistant step 1+2 (founder: "make it a real AI agent"; steps 3-5 later: scheduled morning
  checks, shop memory, WhatsApp customer bot): one box (type or speak) -> Claude tool use over the app's engines,
  anything that saves/changes/sends is a confirm card (see file map `app/agent/`). Tests: tests/test_assistant.py
  (scripted fake API client through the real tool loop). sw.js v19. NOT TRIED LIVE: Haiku's tool choice on real
  Hinglish/Tamil requests (if it picks wrong, set AI_AGENT_MODEL=claude-sonnet-5-5).
- 2026-12-16: AI optional per shop (founder: "customer can enable and use it"): Business.ai_on (migration
  5b1e9c3a7f20, existing shops off; new shops AI_SHOP_DEFAULT, default false; tests set it true in conftest) =
  Settings "AI features" tick, only shown when AI_ENABLED (hidden field ai_shown so other saves don't flip it), audit
  ai_on/ai_off. models.shop_ai(b) = server + shop; web AI getters (pages.get_bill_ai, assistant.get_agent_ai,
  promote.get_ai, places.get_place_ai) go through deps.shop_ai_client(v) -> None when the shop is off; owner.handle
  passes ai=None for WhatsApp free text / photos when off (voice-note speech-to-text is not affected).
  Tests: tests/test_shop_ai.py.
- 2026-12-16: Voice fix (founder: "whatever I speak it only looks for a customer; a list of items says not listed in
  customer"): "cement 10 bags" was Ledger(cement, ₹10). engines/spoken.py reads goods lists (en/Hinglish/hi/ta/te,
  number words, units, "x 45"/"at 45"/"45 rupees" rates); goods win over customer lookup unless a money word is said;
  "Ramesh ko 2 cement bag" / "... for Ramesh" = bill for Ramesh; AI (read_bill) only when names aren't in the item
  list and no rate was said, our own lines if the AI finds nothing; not understood -> assistant (AI on). Panel: chips
  English/Hinglish/hi/ta/te (+ kn/ml/mr/gu/bn when AI on; localStorage bs-voice-key, default = shop language), big
  mic, live transcript, keeps listening through pauses (stops 2.5 s after the last word), "I understood" card with
  editable words + Yes (page opens go on by themselves after 1.3 s), round 🎤 button on every page. sw.js v20.
  Tests: tests/test_voice_items.py. NOT TRIED on a real phone mic (checked in headless Chrome with a fake recogniser).
- 2026-12-16: Full test pass at phone size (412 px, headless Chrome, on Postgres 16 migrated from 297de8a46f3e with
  data; AI paths with a scripted stand-in client): sign-up, setup, every page, purchases, sales bills (per kg), edit,
  returns, customers, suppliers, books, GST, card, voice, assistant, staff, import. Fixed (tests/test_e2e_pass.py): a
  return of goods sold per kg put whole cylinders back in stock (returns.credit_note keeps the line's per); the live
  profit on a new purchase form ignored the supplier GSTIN typed later (app.js re-works ITC on s_gstin input); GST %
  hint "18" on blank boxes that mean 0 % (now "0"); a tap on a suggested Sell at price added digits to it (select on
  focus); Books buttons, P&L/cash book filters and day book scrolled sideways (.row2 wraps, day book li.stack); web
  reminders said "*upi ...*" bot commands (pages._why -> Settings / Plan); voice "gas 5 kg" = 5 cylinders (now kg,
  spoken.Line.said_unit -> sunit alt + kg price), "2 cement bag" made a line "bag", "R32" was split into "R" + 32;
  assistant prices didn't say "before GST"; purchase vouchers could be cancelled from the day book (stock left as it
  was); staff saw Import on More and raw {"detail"} pages (403 on /app HTML pages -> Home with the message). sw.js v22.
- 2026-12-16: Item search (founder: "searching items on sales/purchase invoices loads a long time; 10,000 items must be
  fast; saying stabilizer isn't identified; items are saved in short forms"): every bill/purchase form had every item
  in a datalist (10k seeded items: sales bill 1.7 s server + 2 MB HTML, purchase 0.7 s + 1.6 MB; lots/photos/units
  worked out for all items). Now: search-as-you-type from /app/items/find (engines/item_search.py, see file map),
  forms 21-26 ms and 80-110 KB with 10k items, a search ~35 ms server (row fetch dominates), item list search ranked
  the same way, wanted list + places use it too (for=name: no money). Voice "stabilizer" -> item list of the ones that
  fit; "stabilizer 2" -> bill line with tap-to-pick chips; "stabilizer 4 kva 2" (sizes kva/w/a/hp/mm... stay in the
  name) -> the one item. AI voice drafts get the relevant item names first (item_search.relevant), not the first 300.
  Checked at 412 px in headless Chrome on 10k items (typing, tap, arrow keys, Hindi typed, chips). sw.js v23.
  Tests: tests/test_item_search.py. Not done: public card form (/card/{code}) still lists every item name.
- 2026-12-16: Business-flow pass with synthetic data (founder: "check import, new data, sales and purchases moving
  stock, GST reports per month, export of every report"; tests/test_business_flow.py: a GST shop over Sep-Oct and a
  non-GST shop over Oct-Nov, every figure matched against the invoices). Sales/purchases/returns/cancels moved stock
  correctly (gas per kg, cylinders per piece). Fixed: suppliers could not be imported (now Tally Sundry Creditors,
  "Supplier Name" sheets or a Party Type column; opening dues once, Cr/plain = owed); opening stock "100 Mtr" was
  read as 0 (importer._qty); imported opening stock never reached the books, so the first P&L counted the whole
  stock as profit (importer.post_opening_stock posts the difference, Dr Stock-in-Hand / Cr Opening Balance Adj.);
  GSTR-1 HSN summary added kg and cylinders of one HSN together (key HSN + unit + rate); B2B 0 % lines were a 0 %
  B2B row and missing from Table 8; GSTR-3B now shows cash payable after set-off (gst_reports.setoff, section 49
  order) and credit carried forward; GST page + Excel have month totals (bills, credit notes, net sales, purchases)
  for every scheme; a bill that takes stock below zero says so. Excel downloads (engines/sheets.py, owner only,
  audited): /app/stock.xlsx, /app/customers.xlsx, /app/suppliers.xlsx (ageing), /app/books/{pnl,balance-sheet,trial,
  daybook,cashbook}.xlsx (day book file = every voucher of the period, the page shows 100). Help article 14 updated.
  Not changed (noted): a bill cancelled after its month's GSTR-1 was filed changes that month (a credit note is the
  filed-return way); imported sale prices are taken as before GST.
- 2026-12-16: Where each save goes + faster Save (founder: "after making a bill it doesn't come back to billing; check
  every save routes to the right page; why does submitting a bill take a while"). A saved sales bill (any customer)
  opens /app/bills/{id}?made=1: "Bill saved" card with Next bill, Another bill for <customer>, Share bill (PDF via
  data-share-file), Print / open PDF, customer, Home; a saved purchase opens /app/purchases/{id}?made=1 with Upload
  next / Type next / Pay supplier (#pay). Cancel on New bill goes Home; an item edit with a problem goes back to the
  item. app.js: a POST form's button says "Saving…" (body data-saving) and a second tap sends nothing (data-busy;
  reset on pageshow / 20 s). Slow Save: billform.parse and stock._move loaded every Item as an object (twice; 10k items
  = 1.1 s, purchase 1.9 s with _save_prices/_alt_prices_typed/_save_alt_units/add_new_items) -> stock._items(names=)
  loads only the lines' items (0.2 s each). The bill PDF is made only when it really goes to the customer
  (sending.send_bill takes a callable); the bold PDF font is made in the Docker build and at startup, not in the first
  Save after a deploy. sw.js v24. Tests: tests/test_save_routes.py. Checked at 412 px in headless Chrome.
- 2026-12-16: Bluetooth receipt printing (founder: Shreyans 58 mm Bluetooth thermal printer, Chrome on Android):
  `app/engines/receipt.py` build() = bill -> rows (GST fields for tax invoices / bill of supply, UPI QR when unpaid,
  CANCELLED mark), escpos() = ESC/POS bytes (ASCII rows as printer text, 32/48 columns; rows with Indic or other
  non-ASCII letters drawn with the Noto fonts per script run and sent as GS v 0 rasters, 384/576 dots), preview() =
  PNG. Business.receipt_width 58|80 (Settings; migration 8e4c2a91b7d3). GET /app/bills/{id}/receipt.bin|.png (?w=,
  owner + staff). bill.html includes `_receipt.html`; app.js [data-receipt]: Web Bluetooth (acceptAllDevices + 8
  common printer service UUIDs, first writable characteristic, 100-byte writes; printer id in localStorage
  bs-printer, getDevices() reconnects without the chooser) else RawBT intent (intent:base64,...;scheme=rawbt).
  Permissions-Policy bluetooth=(self). sw.js v25. Tests: tests/test_receipt.py with a simulated printer (tests/escpos_sim.py:
  refuses unknown commands/over-wide lines, printed UPI QR scanned back with OpenCV); headless Chrome with a fake
  navigator.bluetooth got byte-identical output. NOT TRIED on a real printer: if the Shreyans is classic-Bluetooth
  only, RawBT is the way; if long receipts come out garbled over BLE, lower the chunk size in app.js sendBytes.
- 2026-12-16: Bill formats (founder: "multiple bill formats, 58 mm up to A4, PDF to WhatsApp or print, simple bill with
  final price only, GST bill with CGST/SGST/IGST by the customer's GST details"; "Make bill is at the end"):
  bills.bill_format(business, bill, size, style) = asked -> Business.bill_size/bill_style (Settings "Bill format",
  migration b3f7d2e914a6; None = auto: A4 gst for invoices, A5 simple otherwise; plain bills always simple).
  bills.render_pdf(size=58|80|a5|a4, style=simple|gst): 58/80 -> receipt.pdf (page as wide as the roll, two-pass
  height, Noto fonts), gst -> render_gst_pdf on _ScaledPDF (A4 layout widths scaled; A5 fonts x0.8), simple ->
  render_simple_pdf (final_unit = line total / qty incl. GST, one "Prices include GST" line). receipt.build(style=).
  GET /app/bills/{id}.pdf?size=&style=, receipt.bin|png?w=&style=. bill.html: `_bill_out.html` "Print or share" card
  right under the Bill saved card (size + style radios, WhatsApp/share PDF, open PDF, Bluetooth, RawBT, preview;
  app.js [data-billout] rewrites the links). New bill + purchase forms: sticky `.savebar` (total + Make bill / Save)
  above the tabs. sw.js v26. Tests: tests/test_bill_print_formats.py.
- 2026-12-16: Saved bill page (founder: "long scroll, Edit bill at the bottom, no GST split"): Print or share card =
  Share PDF / Open PDF / Bluetooth / RawBT / Edit first, size + format folded in a `details` (summary shows the pick,
  app.js updates it); Return items + Cancel folded at the bottom; the bill card shows per line HSN, taxable, GST % and
  tax, then taxable / CGST + SGST or IGST / round off / total (data-gst-split); a bill without GST tells the owner the
  shop had no GSTIN (link to Settings). sw.js v27. Tests: tests/test_bill_page_layout.py.
- 2026-12-16: Simple or GST bill on New bill (founder: "based on selection at bill generation show SGST CGST IGST"):
  `_gst_pick.html` above the lines. Shop without GSTIN: Simple | GST bill; GST bill shows "Your shop's GSTIN" + legal
  name -> POST /app/bills/gst-on (owner only; Make bill with want_gst does the same) saves GSTIN, scheme regular,
  state from the GSTIN (audit gst_on) and gives the form back taxed with the lines kept; composition shops are told
  they can't charge GST; staff told to ask the owner. GST shop: GST bill | Simple bill = print style only (GST still
  recorded), saved bill opens ?made=1&style=simple; live CGST+SGST vs IGST note from the customer GSTIN/state
  (app.js [data-gst-pick]). sw.js v28. Tests: tests/test_bill_gst_choice.py.
- 2026-12-16: GSTIN from Settings (founder: "GST not fetched from shop setting"): Settings and first setup threw a
  typed GSTIN away when GST type was left on "Not registered"; now a newly typed GSTIN makes the shop regular (an
  existing GSTIN with "Not registered" picked is still taken off), a bad GSTIN is an error, not dropped; New bill's
  GST switch uses a stored GSTIN; floating Speak button hidden on pages with the save bar (header mic stays). sw.js v29.
- 2026-12-17: Fixing mistakes (founder: "delete the mistake so sales and stock reverse", "date change to enter missed
  old bills", "auto stock reset based on current stock"). Delete = the existing cancel, made obvious: "Delete this
  bill (made by mistake)" under the bill title and "Delete this purchase entry" -> confirm page (delete_confirm.html,
  GET /app/bills/{id}/delete, /app/purchases/{id}/delete) listing what is taken back (sale/purchase, GST month, stock
  per item, customer dues / advance kept / cash given back, supplier dues) + required reason (PurchaseBill.
  cancel_reason new); audit detail has number, party, amount, date, reason. Reversals (voucher via books.cancel(on=),
  stock via stock.reverse(on=), credit-book row) are now dated the document's own day, so that month's P&L, GST and
  stock history show neither (before: today). Bill date: shown on top of New bill AND edit (no longer folded), back
  to 1 Apr of last FY (bills.earliest_bill_date; date_problem), flash note when a GST bill lands in an earlier month
  (_old_month_note: GSTR-1 may be filed); edit can move the date within the bill's FY (returns.edit_bill(new_at=),
  ret_err_other_fy). Stock count: engines/stockcount.py + web/stock_count.py (/app/stock/count, owner only): type
  counted qty per item (search/category, 100 a page) or upload count.xlsx (Item + Counted columns) -> Check changes ->
  Save = StockCount (lines was/counted) + StockMove kind `count` (diff, no value: valued at average cost; shortage
  from oldest batches, extra fills negative batches then newest), /app/stock/counts/{id} view + Undo. Migration
  6d1a4c8e2f90. Tests: tests/test_mistakes.py. Checked at 412 px in headless Chrome on Postgres 16.
- 2026-12-17: Overnight phone-size pass 2 (412 px headless Chrome, 10,000 seeded items, assistant on a scripted
  stand-in; founder: "check each feature one by one, fix gaps and merge"). Fixed: voice "Mohan ko 5 mcb" for a new
  customer made a line "5 x Mohan ko" (web/voice._new_name: ko/ke liye/for/to), "Ramesh ko" with one Ramesh Kumar,
  "Suresh ko 2 shampoo" was Rs 2 udhaar (_small_goods: under Rs 100 + goods words), "Mohan 9876543210" was a qty
  (_added_contact -> Add customer), voice pages gst/stock value/wanted/card (#44); stock page sent all 10k rows
  (1.3 MB: now q search + All/In stock/Low/Below zero, 300 rows), Home/wanted worked out all items' stock twice
  (stock.low_rows, summary(item_ids=)), items page stock for shown rows only, bill for a customer without a number
  said "hasn't agreed" (pages._bill_not_sent; nothing for walk-ins) (#45); assistant find_items + Where is used
  substring match (places.find now item_search first: "stabilizer" ~ "Stblzr") and read all items' stock (#46);
  import preview now lists customers already owing (opening due is ADDED) and items whose on-hand changes
  (importer.already), MRP column kept (Product.mrp), "Supplier credit note saved" title (#47); overpaid customer
  shows "Paid in advance" not "-Rs 750", shop city on A4/A5 tax invoice + credit note when no address (#48).
  Checked OK: purchases + price confirm, returns (over-return, refund on a credit bill refused), supplier debit
  note, GST page/3B/GSTR-1 figures, every Excel export, 58/80/A5/A4 PDFs + receipt.bin/png, card public form, staff
  403s, Cancel/Back warnings. Known, not changed: a purchase rate typed incl. GST in "before GST" mode shows
  "5 x Rs 2,000.01" and a preview total Rs 10,499.98 (saved total rounds to Rs 10,500); public card price form
  suggests only the first 200 item names A-Z; import warnings ("GSTIN skipped ...") are English only.
- 2026-12-17: Card QR -> offers list (founder: "when the visiting card QR is scanned they should be added to the
  WhatsApp promotion group automatically"). WhatsApp has no way for an app to add someone to a group (Cloud API groups
  need the person to accept an invite; the regular app has no API), so: /card/{code}/join (🎁 button on the card,
  own QR qr.png?to=join, and an `offers` tick on every request form) = name + WhatsApp number + required tick ->
  card.subscribe(): new Contact or existing one opted in, opt_in_source "card" (a number that sent STOP stays out) ->
  Promote / price-list broadcasts reach them; owner alert `card_new_member`; then Business.card_group_link (group or
  channel invite, validated GROUP_RX; migration 7e3b5a9c1d42) shown as "Join our WhatsApp group". Owner /app/card
  shows the sign-up QR + how many customers get offers. New sales bill payment mode defaults to Cash (founder).
  Tests: tests/test_card_offers.py. Checked at 412 px in headless Chrome.
- 2026-12-17: GSTIN check (founder: "That GSTIN isn't valid" in Settings): gst.clean_gstin now drops spaces, dashes,
  dots, zero-width and full-width characters (NFKC), upper-cases, and fixes look-alikes by position (O/0, I/1, S/5,
  B/8, Z/2...) only when the result passes the checksum; gst.gstin_problem + deps.gstin_error say why one is refused
  (length / state code / layout / check character; strings gstin_*). GSTIN boxes maxlength 15 -> 24 (a pasted
  "33 ABCDE 1234 F1Z5" was cut off), no spellcheck/autocomplete, capitals. Tests: tests/test_gstin_validation.py.
- 2026-12-17: Save messages (founder: "Shop setting save error doesn't look good; verify all the menus"). One style
  everywhere: done = toast above the tabs (✓, goes by itself 3.5-9 s, ✕; base.html data-toast, app.js keepToast; hides
  the Speak button meanwhile); refused = red "Not saved yet" box (role=alert) and, when render() gets
  error_field=<input name>, app.js moves the words under that box (red outline, aria-invalid, opens a folded details,
  scrolls + focuses; typing clears it). deps.back(to, msg, kind) kind ok|info|error, signed with the text (k= in the
  link can't be changed); deps.fail() = back(kind="error") -> the next page shows the red box. ~80 refusals that
  showed as green "done" notes now use fail() (not found, bad amount/phone/GSTIN/photo, limits, books errors...).
  Settings refused keeps everything typed (pages._settings typed=) and says what a UPI ID / review link should look
  like (strings upi_bad, review_bad); New customer "Customer"/"Name" errors replaced (name_bad, bill_pick_customer).
  app.js keeps a POSTed form's typed text for 60 s in sessionStorage and puts it back into that form's empty boxes
  when the page after a redirect shows a refusal. Login/setup notes = .notice. sw.js v31.
  Tests: tests/test_save_messages.py.
- 2026-12-17: Bill design per shop (founder: "bill format customise option as per the user requirements"; "make sure
  all the fields are available"): `app/engines/bill_design.py` Design in Business.bill_design JSON (migration
  9c2e4b7d1a53): PARTS = 28 switches in 6 groups (shop / buyer / lines / totals / pay / end), texts (title for simple
  bills, tagline, contact, terms <= 6 lines, footer, sign_label), font small|normal|large (PDF k_f), heading colour,
  logo + signature = MediaAsset kind logo|sign (prepare_image: white background, trimmed, PNG). REQUIRED_GST parts
  (Rule 46) always print on tax invoices / bills of supply (Design.on(part, gst_doc)). bills.render_* + receipt.build
  take design= (None = saved; bills._head/_buyer_lines/_pay_lines/_end shared); UPI QR now also on A4/A5 (right of
  the payment lines); receipts print the logo/signature as 1-bit rasters (Row kind img). Web /app/settings/bill
  (`app/web/bill_design.py`, owner only): switches, words, images, Preview (formtarget _blank, sample() = made-up
  bill never saved) in any size/style, Save, Reset (images kept). app.js: a submit to a new tab isn't "Saving…" and
  doesn't stop the unsaved-changes check. Help article 06. sw.js v32. Tests: tests/test_bill_design.py.
- 2026-12-17: Barcode scanning (founder: "barcode facility for materials to scan"): Item.barcode (one per item,
  unique per shop; migration 9b4e1f6a2c83), `app/engines/barcodes.py` (clean: spaces/dashes dropped, UPC-A stored as
  EAN-13 "0..."; problem: short/long/check digit for EAN-8/UPC-A/EAN-13/GTIN-14; find/owner_of; looks_like = 6+ digits).
  Items form Barcode box + 📷 (refuses a code on another active item; a removed item gives it up); /app/items?scan=1&q=
  finds the item or offers "Add a new item with this barcode" (?barcode= prefills). GET /app/items/find?code= = that
  item (q that is a barcode puts it first; for=name results now carry id). Bill + purchase forms: "📷 Scan barcode"
  above the lines (form.bsScan: item onto the first empty line with qty 1, same item again = qty + 1; purchase of an
  unknown code -> line's bc<i> "Barcode" box under More details, saved onto the new item by purchases._save_barcodes
  when it has none and no other item holds it; a mistyped bc<i> is refused). Stock count: scan = +1 Counted (row added
  on top when the item isn't on the page); count search matches the barcode. `_scan.html` (in base.html) = camera sheet
  via the browser BarcodeDetector (Chrome Android; EAN/UPC/Code128/39/93/ITF/Codabar/QR/DataMatrix), typed-code box,
  beep + vibrate; app.js catches USB/Bluetooth scanners on any page (6+ keys < 35 ms apart + Enter, capture phase:
  the code is taken back out of the box it landed in) -> a focused [data-barcode-field] box, else the page's
  [data-scan-default] use. No new dependency. sw.js v33. Help article 06. Tests: tests/test_barcodes.py; checked at
  412 px in headless Chrome with a stand-in BarcodeDetector + camera and fast-typed scanner keys. NOT TRIED on a real
  phone camera or a real scanner; iPhone Safari has no BarcodeDetector (type the code or use a scanner there).
- 2026-12-17: Year-end closing, stock adjustment, price changes (founder: "Year end closing / Stock adjustment / Price
  Adjustment"). `app/engines/yearend.py`: Summary of a FY (sales, purchases, stock, profit, GST out/in, written off,
  cash/bank/debtors/creditors on 31 Mar, items below zero, balanced), close() = YearClose row (summary JSON) +
  Business.books_closed_upto (lock), in order and only after 31 Mar; reopen() only the last closed year. Nothing is
  posted to carry forward (one running set of books; reports._opening_stock now = valuation the day before for any
  period after the first voucher/books_from, so a year's closing stock is the next year's opening). Lock enforced in
  books.post (BooksError year_closed) and before trying in bills.date_problem/earliest_bill_date(business),
  returns.cancel_bill/edit_bill (ReturnError year_closed; credit notes dated today still allowed),
  purchases.record/cancel/edit, stockcount.cancel; balance sheet shows profit of closed years and since then.
  Web /app/books/year-end (+ .xlsx, close, reopen with reason; audit year_closed/year_reopened).
  `app/engines/stockadjust.py`: StockCount kind `adjust` + reason (damaged/expired/lost/free/own_use/other_out/found/
  other_in), StockMove kind `adjust` (no value: average cost; lines keep signed qty + value), never more out than in
  stock, back-dated allowed (not future/closed year); /app/stock/adjust (scan = +1 via data-counttable), view, undo.
  `app/engines/repricing.py`: PriceChange (sale price or MRP; up/down % or ₹, margin % on cost; rounding ₹1/5/10 on
  the price the customer pays; filters category/brand/supplier/words; alt (per kg) + batch sell prices follow; above
  MRP unticked; undo only where the new price is still there); /app/prices (owner). Migration 7933e56968ff. Help
  article 20. Tests: tests/test_year_end_adjust_prices.py. Not done: GST ITC reversal for goods written off / given
  free (CA to advise), stock journal voucher for write-offs (the loss sits inside gross profit via closing stock).
- 2026-12-17: Menus like the leading Indian billing apps (founder: "check the successful applications in the market
  and adjust the UIs"; gap study vs Vyapar/myBillBook/Khatabook/Zoho). Bottom bar Home | Sales (/app/bills) |
  Customers | Items | More (deps.nav_tab lights Sales/Items by path for pages that pass tab="more"; Enquiries and
  Promote moved into More + Home tiles, with Back to More). Home: quick tiles (New bill, Purchase, Get payment, Add
  item, Enquiries, Offer, Stock, Bills; staff see their own). More: tiles in groups (Sales, Purchases and stock, Grow
  your business, Accounts and GST, Shop and app; owner-only links hidden for staff, empty groups not shown). Sales
  list: one month at a time (12-month select), search by bill no./customer, All | On credit | Paid (= paid at
  billing; later payments go to the customer's account), month total. sw.js v34. Tests: tests/test_menus.py.
  Next from the gap study: quotations -> bill, quick expenses, sales reports + customer statement.
- 2026-12-17: Quotations (gap study item 2): Quote table (migration 4925c40b58fa; QT/26-27/0001 per FY, lines +
  totals from gst.compute exactly as the bill, `form` = the typed form for Make bill, valid_until, note, status
  open|billed|lost, bill_id). `app/engines/quotes.py` (create, as_bill = transient Bill with quote_no so bills.render_*
  print QUOTATION / "Quotation no" / "Prices valid until" and no payment status, UPI QR, reverse-charge line),
  `app/web/quotes.py`: /app/quotes (Open | Made into bill | Lost | All), /new (bill_new.html with quote_mode: no
  walk-in, date, payment, GST switch or WhatsApp tick; valid days + note), /{id} (Share PDF, Open PDF, wa.me words
  from the owner's phone, Make bill, lost/reopen), /{id}.pdf (a4|a5), /{id}/bill -> New bill form filled in
  (from_quote hidden; pages._quote_billed marks it billed once). Nothing posted until the bill. Owner + staff.
  Links: Sales list, More > Sales, Home tile. Tests: tests/test_quotes.py.
- 2026-12-17: Quick expenses (gap study item 3): `app/engines/expenses.py` (no table: each expense = payment voucher
  Dr expense ledger / Cr Cash or Bank (UPI -> Bank), narration "Expense: <ledger> - <note>"; ledgers made on first
  use under Indirect Expenses with keys exp_rent|salary|power|transport|shop|food|phone|repair|ads|bank|other, or the
  owner's own expense ledgers / "+ New category"; rows() reads them back from 2-line payment vouchers; delete =
  books.cancel dated the expense's day). `app/web/expenses.py` /app/expenses (owner): add form (amount, category
  chips, cash/UPI/bank, date up to ~400 days back and not in a closed year, note), month total + by-category bars,
  list with delete. Home tile "Expense" (replaces Add item), More > Accounts. Tests: tests/test_expenses.py.
- 2026-12-17: Sales reports + customer statement (gap study item 4). `app/engines/salesreport.py` (read-only):
  bills not cancelled in the period less credit notes in the period -> by item (name+unit: qty, sales with GST,
  taxable, cost, profit, margin %), by customer (bills, sales, due now), by day, totals (avg bill, GST). Cost = the
  sale/return stock moves' batch cost_paise (else Item.cost_paise) x qty, cancelled moves left out; an item sold in
  two units shares its cost by value; lines with no item/cost -> profit None + Report.unknown_cost (never guessed).
  `app/engines/statement.py`: credit-book statement (b/f, rows with running balance, closing) + A4 PDF.
  `app/web/reports.py`: /app/reports (owner; Today / This month / Last month / This year or dates, By item |
  customer | day) + /app/reports.xlsx (3 sheets, audited); /app/customers/{id}/statement (+ .pdf, owner + staff;
  default this FY) with Share PDF; customer page has Statement + Quotation buttons; More > Accounts + Home link.
  Tests: tests/test_sales_reports.py.
- 2026-12-17: Screen-by-screen review (founder: "detail analysis screen by screen ... keep it very simple, user
  friendly and very fast"; review doc with top-10 list). First five fixes: floating Speak button only on Home (it
  covered Save expense, Clear, History amounts; top-bar mic stays everywhere); customer credit/payment save without the
  browser confirm and the page after shows an Undo bar (?added=1 + undo_entry); Home starts with a Sold today /
  Collected today / Due strip (owner); top bar shows the page name (deps.PAGE_TITLES / TITLE_SECTIONS -> page_title,
  Home keeps the shop name, a template's own heading block wins); Year-end said "This year ends on <today>" (s.end is
  the figures' end) -> year_end=bounds end, and "Balances on <day> (so far)" until the year is over. sw.js v35.
  Tests: tests/test_quick_fixes.py. Next from the review: searchable customer picker + items-first New bill, search
  as you type (no Show buttons), item/stock cards 30 at a time, books on for older shops' Expense/Purchase.
- 2026-12-17: Customer upload made easy (founder: "Customer data upload"). importer: parse_vcf (phone contacts .vcf,
  quoted-printable names, CELL number first), parse_text (pasted lines "name mobile amount" or copied cells with
  headings; files that aren't lists of people are refused via need_phones), _guess_columns (no headings: the mostly-
  mobile column + first letters column), finish() = _dedupe (same mobile/GSTIN/name in one file once, blanks filled),
  phone_of (first valid mobile in "a / b", Excel 9876543210.0), hi/ta/te + Google Contacts + Khatabook get/give +
  credit limit/days headings (Contact.credit_limit_paise / credit_days set on apply), _norm drops dots ("Phone No."),
  Total rows skipped, ImportData.used_cols/unused_cols shown in the preview, bad mobiles warned. Web: /app/import
  customers section first (📱 Pick from phone contacts = Contact Picker in app.js -> tab rows in `pasted`, src=contacts;
  file incl. .vcf; paste box), /app/import/template-customers.xlsx (Customers + "How to fill" sheet in the shop's
  language, never read back: importer.HELP_SHEET), Customers page link for owners, share target takes .vcf. sw.js v36.
  Tests: tests/test_customer_upload.py; checked at 412 px in headless Chrome with a stand-in contact picker. NOT
  TRIED on a real Android phone's contact picker. Import warnings are still English only.
- 2026-12-17: Home buttons showed as plain links on a phone (founder screenshot): the service worker served the old
  app.css from its cache (cache-first, same link every version). `app/web/assets.py` VERSION = hash of app.css/app.js/
  sw.js/offline.html; base.html links app.css?v= / app.js?v=; /sw.js is served with VERSION filled in (cache name
  bizsaathi-shell-<VERSION>, Cache-Control no-cache, install fetches with cache "reload"). No more manual sw.js
  version bumps. Home: bigger 3-column tiles + a Speak tile; the floating Speak button is hidden on Home.
  Tests: tests/test_static_version.py.
- 2026-12-17: Automatic barcodes + labels (founder: "Automatic barcode generation for the materials"): an item with no
  barcode gets the shop's own EAN-13 `21` + item id (10 digits) + check digit (barcodes.assign / assign_missing; GS1
  in-store range, only valid in the shop) when made in the item form, purchases (stock.add_new_items) or import; a real
  pack code typed/scanned on the item replaces it (purchases._save_barcodes replaces barcodes.generated() codes; blank
  box in the item form keeps the code). Bars drawn in code (barcodes.modules: EAN-13/EAN-8, else Code 128 B/C;
  image() for the printer, draw_pdf() for PDFs; checked by decoding with zxing-cpp). `app/engines/labels.py` (A4 3 x 8
  sticker sheet, 58/80 mm roll rows: name, bars, price with GST as the shop shows it + MRP); receipt Row kind
  `barcode`. `app/web/labels.py`: /app/items/labels (owner + staff; ?id= one item, ?purchase= qty bought rounded up,
  search/category/scan = +1), labels.pdf|bin|png?n<id>=copies&size=a4|58|80&set=1&price=&mrp=&shop=, POST
  /app/items/barcodes (owner: codes for all items without one). Links: Items page, item edit, saved purchase.
  Help article 06. Tests: tests/test_barcode_labels.py. NOT TRIED on real sticker paper / label printer.
- 2026-12-17: Review Top 10, rest: New bill/Quotation customer = one search box (`div.cpick`, data-find
  /app/customers/find -> 8 matches by name/phone with dues; hidden contact_id wins, the typed name = new customer;
  Walk-in chip; only the picked contact is loaded, no list of every customer); old-bill date help folded; Bills,
  Customers, Items, Stock search as you type (app.js `form[data-live]`: 300 ms, swaps `[data-live-results]` by id,
  replaceState); Items list as cards under 600 px (td[data-l]); long help folded behind "How it works"
  (details.hint); Expense / Purchase without books = one-tap Start accounting (`_books_start.html`, POST
  /app/books/enable next= from books.ENABLE_BACK only). Static files versioned automatically (assets.py). Tests: tests/test_top10_part2.py.
- 2026-12-17: Save always in view (founder: "Save buttons are at the last in stock adjust, check other forms too"):
  long forms end in a sticky `.savebar.plain` (Cancel + Save, sticks above the tabs while the form is on screen):
  stock adjust + count (both steps; "n items typed" via data-savecount), Settings, Bill design (Preview + Save), item
  form, visiting card, expense, opening balances, voucher. Item edit (/app/items/{id}) shows the form first and no
  item list. Tests: tests/test_savebar.py (every new long form needs a savebar).
- 2026-12-17: GST inclusive / extra (founder: "Including GST, GST extra options are not working properly"; "sales rate
  after GST entered -> before GST filled automatically"). Item sale prices are kept before GST unless prices_incl_gst,
  but New bill / quote / edit filled them raw whatever the "Rates include GST" tick said (₹100 + GST item billed ₹100
  in all when ticked; a ₹118 MRP item billed ₹139.24 when not): pricing.for_bill() in billform.parse for rates not
  typed, app.js forBill on fill / batch / unit pick, and a tick change moves rates still equal to the item price (typed
  rates stay). Tick now sits above the lines with a worked example (rates_incl_help). Purchase lines with no rate took
  the item's SALE price (billform.parse(purchase=True) -> purchase_paise). Item form: "Sale rate before GST" + "with
  GST" (price / price_gst, pricing.sale_prices / sale_price_typed, kept in step in app.js from the GST % box);
  purchase lines: "Selling price before GST" (sellx<i>) beside Sell at. pricing.with_gst prefers the whole rupee
  (₹84.75 -> ₹100, not ₹100.01). Tests: tests/test_gst_inclusive.py. Checked in headless Chrome.
- 2026-12-17: Growth agent (founder: "I need agent to achieve this milestone" = first 100 paying shops, then 250+): landing page
  (/, 4 languages, Tamil default) with sign-up source tracking (?src=&tag=, QR standees per wholesaler from
  /admin/growth/qr), shop-invites-shop (/join/<code>, owner page /app/invite with QR + share; reward chosen by founder:
  30 free days for BOTH shops once the invited shop first pays, once per shop, days only), founder /admin/growth
  (progress bar to GROWTH_GOAL=250, sources, top inviters, prospect list with stages/follow-ups and wa.me drafts in Tamil/English),
  Monday WhatsApp growth report. Migration f7e083695db4 (Prospect table, Business.signup_source/signup_tag/
  referred_by_id/bonus_days/referral_rewarded_at). Help article 13. Tests: tests/test_growth_agent.py. Shops that start
  on the WhatsApp bot have no source (shown as whatsapp_bot). Tamil drafts need a native-speaker check.
- 2026-12-17: Goal raised to 250 paying shops (founder: "best of best to get 250+ customers"); partner program
  (see file map; migration 2a00b0d03c30: partners, partner_payouts, Business.first_paid_at). Commission per partner is
  typed by the founder when adding them. Tests in tests/test_growth_agent.py.
- 2026-12-18: Margin warning on purchase lines (founder): when this bill's final purchase rate is above the item's
  last cost (pricing.last_costs) and the Sell at now gives less than the usual margin (form's "Usual margin" box),
  pricing.margin_drop -> "Supplier price went up: margin dropped from 20% to 9.1% (your usual 20%)" + "Use ₹156"
  (old margin kept on the new cost, GST added when prices are shown with GST, rounded up to the rupee, never above the
  MRP; strings ln_margin_drop / ln_use_price). Same check live in app.js marginDrop; the button fills Sell at (still
  confirmed on Save like any price change). Tests: tests/test_margin_warning.py.
- 2026-12-18: Social autopilot (founder: "full automation ... not only Monday, aim to improve the views and
  subscriptions"): daily BizSaathi posts to its own Facebook Page + Instagram with learning (see file map), founder
  page /admin/social, Follow links on the landing page. Migration 1a94a898edef (social_posts, social_stats).
  Tests: tests/test_social.py (fake Graph API). NOT TRIED LIVE: needs the Meta app with pages_manage_posts,
  pages_read_engagement, instagram_basic, instagram_content_publish, instagram_manage_insights (app review) and a
  long-lived Page token; Meta renames insight metrics often (post_impressions* went in 2025-26). Not built yet:
  YouTube Shorts upload (YouTube Data API + OAuth audit), Google Business Profile posts (API access request),
  WhatsApp Channel (no API). Captions/Tamil are Claude drafts: native-speaker check.
- 2026-12-18: Master screens (founder: "Hyperlinks are present"; "Why update and add item in the last, Item Master long
  scroll"; "check all the masters"): /app/items has ➕ Add item + Scan on top and no form at the end; the form is its
  own page GET /app/items/new (?barcode= prefills; old /app/items?barcode= links redirect), ✏️ = /app/items/{id}
  (form + photo + batches + new "Remove this item" = POST /items/{id}/remove); a saved item opens the list searched
  for it (?q=). Text links became buttons (`.actions`, `.actions.tools`) on Items, Customers, Suppliers, Expenses,
  item form, New customer; duplicate "← Purchases/Suppliers" links dropped (header Back). Phone item cards hide
  empty Cost/Profit/Stock (td[data-l]:empty), pencil stays right; cost help folded. Staff, Places and Ledgers: the
  add form sits above the list behind ➕ (details.addbox, open when the list is empty). Suppliers: ➕ Purchase bill.
  Tests: tests/test_savebar.py (item list + masters).
- 2026-12-18: Google Play (founder: "how to proceed" with publishing; earlier PWA-only decision reversed): `android/` =
  Trusted Web Activity on android-browser-helper 2.8.0 (package in.bizsaathi.app, target SDK 36, opens /app?twa=1,
  share target -> /app/share-in, web push via DelegationService), built + signed by Actions "Android app" (manual
  run; secrets ANDROID_KEYSTORE_B64/PASSWORD; upload key kept by the founder, never in the repo). `app/web/legal.py`:
  /.well-known/assetlinks.json (ANDROID_PACKAGE, ANDROID_CERT_SHA256 = upload key default + Google's app signing key
  to add), /terms, /delete-account (public) and /app/settings/delete (owner: founder ticket category
  account_delete + WhatsApp alert; deleting the data is manual for now). Privacy notice rewritten for Play (camera,
  mic, contacts picker, processors). Play payments policy: app.js hides [data-buy] (plan page) inside the Play app.
  New icon (B + gold rupee coin) for web + Android. Tests: tests/test_play_store.py. NOT BUILT HERE (sandbox can't
  reach dl.google.com): the PR's Actions run is the first build; not tried on a phone.
- 2026-12-18: All master files in one go (founder: "3 or 4 item master files, customer master and vendor/supplier
  master separately; upload them once"): /app/import top section = `<input name=file multiple>` (up to
  importer.MAX_FILES=10, each <= 12 MB; the form is read by hand in imports.import_upload because a browser sends an
  empty file box as a nameless part). importer.parse_many -> parse() per file (a broken/empty file is listed in
  ImportData.files with error bad|nothing, not fatal) -> combine(): customers/suppliers deduped across files,
  _dedupe_items (same name once, blanks filled: an item list + a stock list), warnings prefixed with the file name.
  kind_hint(file or sheet name: item/product/stock/material/price list | supplier/vendor/creditor | customer/debtor/
  client, + hi/ta/te words; two kinds named = None) settles sheets the columns can't (only Name + Price -> items,
  Name + Qty -> items under a "Stock" name, "Name" in a vendor file -> suppliers); _rows now gives (sheet title,
  rows). Party.bal_raw keeps the balance cell so POST /app/import/{id}/kind (f, to) = importer.move_file re-reads
  balances the other way when the owner says a file's people are suppliers/customers. Tests: tests/test_import_many.py.
- 2026-12-18: GSTIN lookup (founder: "extract customer details using GST number"): `app/engines/gst_lookup.py`
  basics() = state + PAN + holder kind from the GSTIN itself (free); lookup() = legal/trade name, address, pincode,
  status from the GST registry via Cashfree Secure ID (env GST_LOOKUP_CLIENT_ID / _SECRET / _SANDBOX; unset = free
  part only), cached in GstinRecord (public registry data, NO business_id on purpose) 30 days (not found: 2 days);
  only real provider calls count: plan kind `gst_lookup` (basic 25, pro/trial 100, clinic 50 a month; give_back()
  when the call fails). POST /app/gstin/lookup (CSRF, owner + staff, JSON; `web/catalog.py`). `_gstin_fill.html`
  under the GSTIN box on New customer, customer page, New bill buyer details, purchase supplier: app.js sets the state
  from the first 2 digits as typed, a full GSTIN (or the button) fills only EMPTY name/company/address; Cancelled /
  unknown GSTIN = amber warning. Nothing is saved until Save. Migration 6bcd0593a7cd. NOT TRIED LIVE: needs a
  Cashfree account (sandbox first). Tests: tests/test_gstin_lookup.py.
- 2026-12-18: Items list top (founder screenshot): search + category side by side (`.fields.find`, placeholder
  it_search_ph), the 4 tools an even 2 x 2 grid with room above (short labels it_labels_short / it_import_short),
  no "No category (n)" heading when it is the only group, ✏️ a round 40 px button. Tests: tests/test_savebar.py.
- 2026-12-18: Where things are redesign (founder screenshot "Better UI required"; "Video not show"; "flow mistake"):
  /app/places = search first (one row, item suggestions, picking one looks it up), counts strip (places / items placed /
  no place yet) or a 3-step start when empty, "Add a place" folded (also when empty), places as photo cards (🎥 badge).
  ShopPlace.photo_ids (every picture, first = photo_id) + from_video (migration 5d2f8a1c7e64): all photos / all 6 video
  frames are kept (before: only the first) and shown as a swipe gallery on the place, the tick page and find results;
  pictures shown as thumbnails right after picking (app.js thumbs, [data-thumbs]); videoFrames waits for loadeddata,
  handles Android recordings without a duration, 45 s guard, toast place_video_failed instead of silently dropping the
  video. Flow: a saved place whose photos couldn't be read (AI off / limit / failed) = grey tip + place page #additem,
  not the red "Not saved yet" box; place page = add item (auto-adds on pick) above the list, new photos/video always
  possible (also without AI: "Save photos"). Templates `_place_media.html`, `_place_gallery.html`. Tests in
  tests/test_places.py; video frames checked in headless Chrome with a real mp4. NOT TRIED on a real Android phone.
- 2026-12-18: Buttons instead of text links (founder: "Lot of HYPERLINK are found in the application, change them
  as trendy one"): action links on ~35 pages (downloads, Fill from document, Quotation, Reports, Suppliers, Labels,
  Settings hints, pagination, card Back, login switches) are `.btn alt` / `.actions.tools` / new inline pill `.btn sm`;
  `button.link` is a pill too; "← X" links repeating the header Back removed (books pages, bill, purchase, place,
  stock item, find). Text links stay in list rows, table names, legal prose. Tests: tests/test_link_buttons.py.
- 2026-12-18: Visiting card redesign (founder: "Update digital visiting card ui properly"): `_card_head.html` = card
  face (logo from Bill design via public /card/{code}/logo.png, else initials badge `card.initials`; name, tagline,
  city on a green band; round Call / WhatsApp / Directions / Save buttons; contact rows with "WhatsApp only" badge),
  offers banner `.vc-join`, needs as tiles `.vc-need`, language chips; request/join/done pages start with
  `_card_mini.html` and use `.chips.radio` choices; poster = printable standee (🖨 [data-print-page] -> window.print,
  @media print hides the header); owner /app/card: Live/Off badge, preview of the face, QR codes in one grid
  (`.qr-grid`), settings in fieldsets with an on/off switch. Global fix: input[type=radio] no longer 100% wide (radios
  sat far from their labels). Tests: tests/test_card_design.py.
- 2026-12-18: Place video kept (founder: "video capturing is converted in images ... can we correct it"): app.js
  smallVideo() plays the picked video muted into a canvas (<= 480 px) and records it again with MediaRecorder (WebM
  vp9/vp8, else MP4; ~1 Mbit/s, first 30 s: a 16 MB 10 s 1080p clip became ~1 MB in ~12 s) into the hidden
  [data-video-out] box `video`, next to the 6 frames (still what the AI reads and the cards show). ShopPlace.video_id
  (migration 8a3c6e1f0b27), MediaAsset kind video (first bytes must be WebM/MP4, <= 12 MB), GET
  /app/places/video/{token} with byte ranges (206/416), played on the place page + find results (poster = first
  frame; fixLength() for WebM without a length). Phones without MediaRecorder keep the frames only (toast). Tests in
  tests/test_places.py; checked in headless Chrome with a real mp4. NOT TRIED on a real Android phone. Videos sit in
  the database like other media: move to DO Spaces when volume grows.
- 2026-12-18: Same look on every screen (founder: "check the similar user experience across the application"; pass
  over ~40 shop pages at 412 px). The top bar names the page, so a page no longer repeats it as its first h2 (~30
  pages; titles that change go in `{% block heading %}`: Add item / Edit: X, Tax invoice, Upload a supplier bill,
  Bank book, Statement: X, a ledger's name; /app/items shows "n items"). Add buttons use `<b class="plus">+</b>`
  (no ➕ emoji: it showed grey on green). Filters are `.chips` everywhere (stock + year-end had amber `.picks`).
  GET forms with a date/month (GST, reports, P&L, balance sheet, cash book, expenses, statement) have `data-auto`:
  a change opens that period at once, Show button only without JS. Add forms sit on top behind `details.addbox`
  (enquiries, wanted list; open when the list is empty; #add in the link opens it). Empty lists = `.empty`
  (purchases no longer shows table headings over nothing). Excel downloads = `.actions.tools` at the end of the
  page. Purchases list uses `_books_start.html` like Expenses / New purchase. Customers: Add on top, Upload as a
  tool, then search (like Items and Bills). File pickers styled (::file-selector-button). Tests:
  tests/test_consistency.py (new pages must not repeat the top bar, use + not ➕, chips, data-auto on date filters).
- 2026-12-18: Bulk selection (founder: "Item master multiple line item selection ... bulk delete or add similar
  location or add similar picture; likewise wherever we do bulk activities"): `_bulk.html` (toggle ☑ Select, row
  box `input.selbox name=ids form=<bar id>`, fixed bar above the tabs with n selected / Select all / Close, actions
  + panels) + app.js [data-bulk] (ticks kept through search-as-you-type via event bs:swapped, ticked rows no longer
  shown sent as hidden ids, Enter in a panel = its own button); deps.picked_ids (<= 500, handlers still filter by
  business_id). Items (owner): POST /app/items/bulk remove | place (existing, new, none) | category | photo (one
  MediaAsset shared by all; photo_urls maps per item) | webphoto (item_images jobs of 30, clears photo_src "none")
  | labels (-> /app/items/labels?ids=). Place page: /places/{id}/bulk off | move; wanted list /wanted/bulk;
  expenses /expenses/bulk delete (closed-year ones skipped + counted); enquiries /leads/bulk won | lost | follow;
  quotations /quotes/bulk lost (open only). Not done on purpose: bills/purchases (delete needs a reason each and
  reverses GST/stock), customers (reminders send messages; ask first). Tests: tests/test_bulk_select.py.
- 2026-12-18: One open line on bills (founder: "Why always 3 row open in purchase and sales bill, only 1 row"):
  `_lines.html` shows the filled lines + ONE empty card (was at least 3); app.js growLines() shows the next card once
  every shown card has an item and a price (rate, purchase rate or line total); "+ Add line" only while no empty card
  is shown. Same on New bill, quotation, purchase and their edit forms. Tests: tests/test_one_open_line.py.
- 2026-12-18: Item picture + place (founder screenshot: "add picture from web not working", "find picture not proper",
  "add place not properly placed"). item_images.queries_for = full name, then without sizes/models ("18W", "1200mm"),
  first 3 words, last 2 (free searches need every word to match: long names found nothing); get_search() =
  chain(Brave or Openverse, Wikimedia Commons); Openverse uses its https `thumbnail` (originals were often http / huge
  / redirects, which download() refuses); look() -> found | none | failed (search unreachable: own message, item not
  marked "none" so the job retries; stops after the first unreachable try). Item page: Take photo / From gallery
  save at once (form[data-photo-pick]; plain file box + Save only without JS), Find on the web + Google Images link
  (owner saves a picture, then From gallery), "Kept at" card (POST /app/items/{id}/place: pick a place or type a new
  one). /app/places: Add a place sits right under the search. NOT TRIED LIVE: Openverse / Commons from DigitalOcean
  (anonymous limits on cloud IPs are tight: set BRAVE_SEARCH_KEY for product photos).
- 2026-12-18: Simple sales rates (founder: "after GST field should show the final price of the item", "make the rates
  simple", "after making a bill the page shows all the items again", "how does a new item category get added"):
  a GST bill's line = Qty, GST %, "Price per piece with GST" (rate<i>, the price the customer pays) + "Price before
  GST" (ratex<i>; app.js keeps them in step, a changed GST % works the with-GST price out from the before-GST one;
  billform.parse takes ratex when rate is empty), one sum "2 × ₹2,950 = ₹5,900 · GST ₹900 included"; discount, HSN,
  unit folded. The "Rates include GST" tick is gone: bill_new.html posts a hidden incl=1 on GST bills, and
  pages._bill_form turns rows typed before GST (older bills, drafts, quotations) into with-GST rates
  (lines.to_incl; bill discount via lines.bill_disc_incl so an edit keeps the bill exactly). Page after Make bill
  (?made=1) folds the bill's items (details data-billfold) and the stock card (open when stock went below zero).
  Item form: category chips (tap fills) + "type a new name to start a new category"; a category typed another way
  joins the existing one (catalog._same_category). Tests: tests/test_simple_sale_rates.py.
- 2026-12-18: Spacing on every screen (founder: "many buttons are touching the next fields"; "why wasn't testing done
  at this level"): the HTML tests never drew a page, so touching boxes went unseen. tests/layout_check.py draws every
  shop page (+ public login/card pages) in headless Chrome at 390 px via Playwright, requests served in-process by the
  TestClient, all <details> opened, and measures every pair of buttons / button-links / chips / fields: closer than
  6 px = fail (tests/test_layout_spacing.py; never skipped in CI; LAYOUT_SHOTS=<dir> saves screenshots). First run
  found 21 pages. Fix = one rule at the end of app.css ("Spacing system"): stacked controls / control rows get 10 px
  top margin at zero specificity unless the parent is a row/grid with its own gap; components set margin-bottom, not
  `margin:0 0 x` (that zeroes the top). New pages: add them to layout_check.STATIC (or pages()).
- 2026-12-18: Round off (founder: "Invoice round off to the nearest value final total; price should be rounded off
  for all the items"): gst.compute rounds EVERY sales total to the nearest rupee (round_rupee default True; False only
  for line workings and purchase bills, which must match the supplier's printed total), so simple bills, WhatsApp
  bills (bills.create_bill: taxable = exact, round_off line; books post it), quotations and credit notes (older
  exact-paise bills' notes stay exact) end on a whole rupee. Bill page shows Round off on simple bills; the New bill
  totals box (data-round) shows the round off + rounded total live. pricing.with_gst (+ app.js withGst) always
  rounds the price with GST to the rupee (₹85 + 18% = ₹100, not ₹100.30). Tests: tests/test_round_off.py.
- 2026-12-18: Change prices search (founder: "Price Change is not able to search material ... not clear and user
  friendly"): the words box only matched exact text in name/brand/HSN ("stabilizer" never found "Stblzr 4KVA"), and the
  owner saw nothing until a % was typed. repricing.matching_words = the bills' item_search (short forms, spellings,
  typos, brand/category words) + plain text in name/brand/category/HSN/barcode + scanned barcode. /app/prices = step 1
  "Find the items" (GET data-live: search + category/brand/supplier, matching items listed live with prices, first 30
  + "and n more"; hidden copies of the filters inside the live block go with form=rpform), step 2 "How to change";
  "No item found" told apart from "found, but no price would change". Tests: tests/test_price_search.py.
- 2026-12-18: Past bills inside the bill screens (founder: "View previous purchase bills should be inside purchase
  bill, proper filters to identify the correct bill; likewise sales"): `_bill_tabs.html` = New bill | Past sales bills
  (or Past purchase bills) on top of /app/bills/new + /app/bills and /app/purchases/new + /app/purchases (not on edit
  or quotation forms); More no longer has separate Bills / Purchase bills tiles; /app/bills title "Sales bill",
  /app/purchases "Purchase bill". `app/web/pastbills.py` (pure): period() = From/To dates (frm/to) win, then quick
  periods today|yesterday|week|month|last_month|fy|last_fy|all or a month "YYYY-MM" (old ?month= links still work);
  item words on any line (name/code/HSN), amount from-to (amin/amax via money.parse_amount), sort new|old|big|small.
  `_past_filters.html` (search, Period select, folded More filters with "n on") + `_past_chips.html` (status chips keep
  the other filters, days shown, Clear filters). Sales: search also by customer phone, chips All | On credit | Paid |
  Cancelled; purchases: search also supplier GSTIN / original invoice no., chips All | Purchases | Returns | Cancelled.
  Rows show the first item names. app.js: date inputs trigger the live search; a quick period clears the dates.
  Tests: tests/test_past_bills.py.
- 2026-12-18: Select tidied (founder: "Select option ui adjustment is required"): ☑ Select sits on the list's heading
  line (h2.withsel / .countrow, not a row of its own) and reads "✕ Cancel" while ticking (data-on); each row's own
  buttons carry data-rowacts and hide while ticking (body.picking); a tap anywhere on a row ticks it (a row's link
  doesn't open). Tests: tests/test_bulk_select.py.
- 2026-12-18: Full test pass (founder: unit, UAT, regression, penetration, load, security, compliance; menus with mock
  data). 1,014 tests, ruff, bandit, pip-audit clean; migrations up/down/up + `alembic check` on Postgres 16; 40 Home/More
  menu links open the page they name; 48 UAT steps (GST intra/inter bills, walk-in, purchase, return, payment,
  statement, expense, quotation, every PDF size, every Excel export) on SQLite and Postgres; scripted pen test over all
  255 routes (no /app or /admin route without login, every /app POST needs CSRF, shop B can't open shop A's ids,
  webhooks/tick signatures, lockout, XXE, zip bomb, 13 MB upload, open redirect, XSS/SQL-like input); every voucher
  balances. Fixed: /, /signup, /forgot and other public pages had no CSP / X-Frame-Options (SecurityHeaders now on
  every HTML response; /pay and /shop allow their inline <style>), no HSTS (now outside dev), staging served /docs +
  /openapi.json (off outside dev), items list thumbnail used a style attribute the CSP blocked, Stock page built a
  StockMove object per move (now column rows; 10k items 456 -> 152 ms). Load (4-core box, 1 uvicorn process, all users
  on one 10k-item shop): ~12 requests/s, p95 under 0.5 s for 1 user, ~4 s at 25 users, ~8-10 s at 50: one process
  is the limit (add instances or workers when shops grow). Tests: tests/test_security_headers.py.
- 2026-12-18: Stock count + stock adjustment in one menu (founder: "Merge keep in 1 menu"): More and the Stock page
  have one "Stock count & adjust" entry (/app/stock/count); both pages start with `_stock_modes.html` = two-button
  switch (`.chips.modes`) Count shelves | Add / remove, with one line saying what each does; top bar title stk_title
  on both. Routes and engines unchanged. Tests: tests/test_stock_one_menu.py.
- 2026-12-18: Supplier order lists (founder: "Wanted list is the list for a vendor; add multiple items under a selected
  vendor or general to all vendors; share in WhatsApp; PDF export; edit, delete; mark ordered; multiple lists for the
  same vendor"): see file map (orderlists). Migration 9289fc4c714a. Lines change only while the list is not ordered
  ("Not ordered yet" first). Tests: tests/test_order_lists.py; layout_check covers the new pages.
- 2026-12-18: Usability walkthrough (founder: "Lot of issues I have identified, still how many would be available?"):
  every shop page drawn at 390 px with mock data + the bill / payment / credit / purchase flows tapped through in
  headless Chrome. Fixed: a purchase price typed WITH GST changed by itself when the item's GST % filled in from the
  search or was changed (₹118 -> ₹139.24; app.js reanchor(): the typed cost / line total stays and the rate is worked
  out again); a customer name typed on New bill / quotation without tapping a suggestion made a duplicate customer
  (credit.contact_for_typed_name: one exact match = that customer, several = "pick the right one", strings
  cp_many_same); English counts of one ("1 bill", "1 item was", strings._one in t()); customers list shows the mobile;
  no reminder button for a customer who can't get messages (link to the number + consent box instead); Home's second
  "Total due" card is "Dues by age"; "0 days" -> Today; low stock / to order are buttons; More tiles 3 across on phones
  (words broke mid-word); shorter search placeholders; New bill top bar says "Sales bill", photo/quotation as chips,
  "Send the bill to the customer on WhatsApp"; voucher lines stacked (ledger names readable); purchase view laid out
  like the sales bill (no empty columns); purchase rate box at the top of its column; price change selects two across;
  expense "New category name" only after + New category (generic data-show-if="name:value" in app.js); visiting-card
  scan says "Read the card"; delete account button red; headings inside long forms spaced; label copies/stock labelled.
  Tests: tests/test_walkthrough_fixes.py (incl. a headless-Chrome check of the purchase price). Left for other threads:
  past bills/filters inside the bill screens, Stock count + adjustment in one menu.
  Second pass (founder: "repetition, improper end points, proper redirection, Home / Back button, screen names"): 144
  screens crawled from every link: no broken /app link, Back on every page except the 5 tab pages, tab bar on all.
  Fixed: a single bill / purchase / supplier / quotation / stock item / place now names itself in the top bar
  (heading block; the repeated h2 dropped); a payment taken from Get payment returns there with Back (from=payments);
  the bill page's second Delete button (inside "Return items") removed.
- 2026-12-19: Bill screens tidied (founder: "Sales bills back goes Home, Purchase bills back goes to previous purchase
  then More: not consistent"; "Past sales bills: back button disappears"; photo/document + quotation buttons "not set
  properly"; More still had "Bill from photo or document" / "Purchase bill from photo or document"). New and Past of
  both screens: header Back = Home (/app/bills is no longer back-less; New bill for a customer still goes back to the
  customer); the New | Past switch uses location.replace (app.js a[data-tabswap], asks first when the form was typed
  in) so Back leaves the screen in one step. `_bill_tabs.html` now also holds one tool row `.actions.tools.billtools`,
  the same on New and Past: sales = Photo or document + Quotations, purchase = Photo or document + Return + Suppliers
  (strings pb_from_doc, pb_return); the separate rows/chips on each page and the two More tiles are gone.
  Tests: tests/test_past_bills.py, tests/test_cancel_back.py.
- 2026-12-19: Back on every menu (founder: "Like wise check the position of back button and redirection in all the
  menu"). Audit of 163 screens at phone size: ← always top-left in the header and on every screen below the tabs, but
  each page's ← was ONE fixed parent, so Stock / Expenses / Reports / Enquiries / Promote / Wanted opened from Home
  went back to More, Quotations from New bill went to Past sales bills, Price change from More went to Items, and
  after Save ← could only reach the fixed parent. Now app.js keeps the tab's trail of screens (sessionStorage bs-nav,
  history.state.bsN = entry number) and ← = history.go back to the screen before, in one tap (the phone's Back then
  agrees): a saved form page (it has an a[data-cancel]) leaves the trail; ?made=1 cards and POST-rendered pages
  (body data-posted) leave it once you go on; a screen already on the trail cuts it back (no loops); bottom tabs and
  back-less roots start a new trail. The template back_to stays as the link for a fresh tab / no JS. Count | Adjust
  switch uses data-tabswap (replaces the page). Live search replaceState keeps history.state. Save redirects audited:
  unchanged. Tests: tests/test_back_trail.py (headless Chrome tap-throughs).
- 2026-12-19: Menu gaps (founder: "customer form and item master form don't have Back"; "Year end also present in
  books"; "customer not in the More tiles"; rename More; "check duplicate screens, missing menus, missing buttons").
  Only Home is back-less now: Customers, Items and the Menu screen got ← (link /app; the trail still goes to the
  screen before). "More" is now "Menu" (strings `more`: Menu / मेनू / மெனு / మెనూ; help articles + bot/web texts
  say "Menu →", stale "More → Bills" paths now "Sales → Past sales bills"). Menu tiles: + Customers, + Get payment
  (Sales group); Year-end closing only inside Books; Wanted list icon 📋 (was Quotations' 📝). Clear beside Save on
  the customer page's credit / payment forms and on Return items. tests/test_menu_gaps.py crawls every /app screen
  from links: ← on all but Home, every typed form has Save + Cancel/Clear, no duplicate Menu tiles or icons.
- 2026-12-19: Visiting card round 2 (founder: "needs further improvement"; "Why join group not visible properly, each
  requires multiple action"): when Business.card_group_link is set the card shows a big `.vc-group` button straight
  to the group (one tap, above the offers sign-up) and the owner page has a group QR (/card/{code}/group -> 303 to the
  link; qr.png?to=group); without a link the owner is told to add one (#cgroup). Card colour themes (card.THEMES
  green|blue|maroon|orange|purple|black; Business.card_theme, None = green; `.vc.t-<name>` sets --c1/--c2, app.js
  swaps the preview live), short action labels (full words in aria-label), Pay by UPI button (card_pay, only with
  Business.upi_vpa: upi://pay link), Share button, GST registered chip + GSTIN row, email + website rows
  (card_email, card_website https only; migration b4e7c2d9a1f3). Card as a picture: /card/{code}/card.png =
  promote/media.visiting_card (1080x1350, band + logo/initials, rows that fit, QR, URL) for WhatsApp Status, shared
  from the owner page and the poster. Tests: tests/test_card_round2.py.
- 2026-12-19: Card edit tab (founder: "Visiting Card lengthy scroll to edit"): /app/card has a two-tab switch on
  top for the owner (`[data-card-modes]`, data-tabswap): Card & QR (preview, link, picture, QR codes, offers) and Edit
  card (/app/card?view=edit = the form alone, first on the page; a card that is off opens on it; refusals go back to
  it via card.EDIT_URL; Cancel returns to Card & QR). QR codes never carry the number/address (fixed /card/{code}
  links + redirects), so printed QRs keep working after edits. Tests: tests/test_card_round2.py.
- 2026-12-19: Virtual shopkeepers (founder: "virtual users ... so application can become stronger"; within Google
  Play rules): `vusers/` (README there) = 4 made-up shops (ta hardware GST, hi kirana no GST, en electrical wholesale
  IGST, te gas) seeded by `app/scripts/virtual_shops.py seed` ("[TEST]" names, signup_source virtual_user, mobiles
  99999000xx owners / 99999001xx staff; refused on ENV production or with WA_ACCESS_TOKEN). `python -m vusers.run`
  = each shop's day over HTTP with the page's own form fields (day.py), all shops at once + rush hour (N counters
  Make bill together), phone pass in Chrome 390 px (phone.py, ~70 screens in the shop's language), checks (stock moved
  exactly, with --db books/numbers). Refuses any host but local, staging (--staging) or VU_ALLOWED_HOSTS. Actions
  "Virtual shopkeepers" nightly 2 am IST: local Postgres copy, + staging when secret VU_PASSWORD is set and the shops
  were seeded there. Found + fixed: the same New bill form sent twice made two bills (Bill.form_key one-time key,
  unique per shop, migration 414151bf81ef; a repeat opens the first bill, strings bill_already_made); Tamil Home 39 px
  wider than the phone so the Menu tab slid off (.stat wraps long words; layout_check measure="wide" in ta/te in
  tests/test_virtual_users.py). Clean: 20 counters at once, no duplicate bill/invoice/voucher numbers, books balance.
- 2026-12-19: Item + expense categories (founder: "Category for item master: how it shall display or filter or how
  to include a new category"; "Category for expenses can be shown in better UI"). `app/engines/categories.py`: a
  category = Item.category text (case ignored) + Business.item_categories (JSON, names added before any item is in
  them; migration 81fbffc91680); all_of (name + item count), same (typed name -> existing spelling; item form + bulk
  Set category use it), add, rename (onto an existing name = merge; inactive items follow too), remove (items stay,
  no category). /app/items: category dropdown replaced by a sideways-scrolling chip row with counts (All, each
  category, No category, ✏️ Edit categories for the owner) inside the live results; Add item from a category
  prefills it (?cat=). /app/items/categories (owner): + New category, See items / Add items, Rename or remove.
  Bulk Set category has tap-to-fill chips (data-catpick="<input id>"). Expenses: category tiles with a picture
  (expenses.ICONS, own ledgers OWN_ICON), 3 across, most used in the last 90 days first and pre-picked; month bars
  show icon + share % and are links (?cat=<value> -> list of that category only, Show all). Tests:
  tests/test_item_categories.py.
- Open before launch: production app + Meta + Razorpay accounts, run `app.scripts.ai_smoke` and `app.scripts.ai_eval`
  live, native-speaker review of hi/ta/te text, Meta approval of templates (price_list is MARKETING), open items in
  SECURITY.md (WhatsApp 2-step PIN on founder phone, consent wording, privacy notice, database backups).
- Translations in strings.py, packs.py HELP and templates.py are DRAFTS by Claude: native-speaker review before launch.
- Known gaps: `overdue` (PR #1) shows days as "75d" (English-only; move to strings.py) and the AI interpreter
  doesn't know `overdue` yet (add action + intent mapping); owner_alert template now ends with fixed text (Meta rejects bodies ending in a variable); contact cards from the owner are treated as consent.
- Billing gaps: plan change/cancel is manual by the founder (support ticket); BizSaathi's own subscription invoices are not GST invoices yet; Razorpay plans must
  be created in the dashboard and listed in RAZORPAY_PLANS; live Razorpay not tried (test mode first).

## BUSINESS OS PLAN (founder, 2026-12-12) — READ BEFORE BUILDING ANYTHING
Replaces the 2026-12-11 scope freeze + pilot plan. BizSaathi becomes **an AI-run back office for Indian dealers,
distributors and traders** (tools, hardware, electrical, industrial supply, showrooms): full accounting that
REPLACES Tally, inventory, GST billing, RFQ, documents, customers, new business and social channels, with agents
doing the work. WhatsApp stays as a channel (customer messages, owner chat/voice), no longer the login.
Founder decisions: replace Tally completely; login = mobile+password+SMS OTP, email+password+email OTP, Google
sign-in; agent autonomy is a per-business setting; daily cloud agent PAUSED during the rebuild.
Pricing changes (founder to set, roughly ₹999–2,999/month); plans.py prices stay untouched until then.

Design rules (on top of the invariants):
- Accounting is double-entry: every voucher's debits == credits (integer paise), checked in code before saving.
  Vouchers are append-only; cancel/amend = reversal voucher. Financial year Apr–Mar, number series per type per FY
  (GST invoice numbers ≤ 16 chars, unique per FY). Books close per FY with opening balances carried forward.
- GST rates are data on the item (no hardcoded slabs; India changed slabs in 2025). Intra-state = CGST+SGST,
  inter-state = IGST, decided from the business state vs place of supply. Round-off line to the rupee.
- Stock moves only come from vouchers (sales, purchase, stock journal, notes). Valuation: weighted average.
- AI never computes amounts or tax: it extracts/drafts, code recomputes, mismatches are flagged to the owner.
- Agents act only through the same engine functions as the web app, each action logged (who = agent name).
  Autonomy per agent per business: off | draft (owner approves) | auto (act, then tell). ALWAYS need approval
  whatever the setting: moving money, new/changed prices or discounts, cancelling vouchers, deleting anything,
  messages to people without consent, anything filed with the government.
- Existing credit book (LedgerEntry) keeps working; phase 1 posts it into the new books for businesses that
  switch on accounting.

Phase 1 — foundation (tick off in order; tests with each item)
1. [x] Accounts + login: `User` (mobile, email, scrypt password, Google sub) linked as Business.owner_user_id and
   StaffUser.user_id (no Membership table; an `accountant` staff role comes with item 3). Mobile/email + password,
   SMS (MSG91) / email (SMTP) codes, Google OIDC, sign-up, verify, reset, lockout, logout-all. Existing WhatsApp
   owners/staff link automatically when they verify the same mobile. Founder = verified FOUNDER_WA_ID + PIN.
2. [~] Company + masters (business GSTIN/legal name/state/address/prefix/bank in Settings, items master, customer
   GSTIN/company/address/state, chart of accounts + add ledger done; party_type/credit_days/reorder_level columns exist
   but no UI; suppliers UI, opening stock as vouchers not yet; FY is fixed Apr-Mar): business legal name, GSTIN (checksum), state, address, FY start; chart of accounts
   (Indian groups: Capital, Loans, Current Liabilities/Sundry Creditors/Duties & Taxes, Fixed Assets, Current
   Assets/Sundry Debtors/Cash/Bank/Stock, Sales, Purchase, Direct/Indirect Income/Expenses); parties
   (customer/supplier with GSTIN, state, credit limit/days); items (SKU, name, HSN/SAC, unit, GST rate,
   sale/purchase price, reorder level, opening stock).
3. [~] Vouchers + GST invoicing (GST invoice + PDF + discounts on Bill; double entry done: every bill/credit/payment
   posts a voucher once books are on, manual receipt/payment/contra/journal + cancel on web; purchase voucher with
   input GST + supplier debit notes + supplier payments done. Not yet: customer credit notes, quotation/sales order,
   invoice by email): sales, purchase, receipt, payment, contra, journal, credit/debit note;
   quotation and sales order (non-accounting); invoice PDF (GST format, HSN summary, amount in words, bank/UPI
   QR); send by WhatsApp/email.
4. [~] Inventory (stock moves from documents, summary, item ledger, low-stock done; godowns not): stock moves from vouchers, stock summary, item ledger, low-stock alerts, godowns (optional).
5. [~] Reports (day book, ledger, trial balance, P&L, balance sheet, cash/bank book, payables ageing, GSTR-1/3B
   data + export done; stock valuation on /app/stock; year-end close done; not yet: per-bill receivables): day book, ledger, trial balance, P&L, balance sheet, cash/bank book, receivables/payables ageing,
   stock valuation, GSTR-1 data (B2B/B2CL/B2CS/HSN/docs) + GSTR-3B summary, CSV/Excel/JSON export.
6. [~] Move-in (customers + opening dues + items from Tally XML / Excel / CSV done; outstanding bills, credit-book
   posting not yet): import masters, opening balances and outstanding bills from Tally (XML export) or Excel;
   post the old credit book into the books.

Phase 2 — RFQ, purchases, documents
7. [ ] RFQ in (customer asks → agent drafts quotation from items/prices → owner sends → follow-up) and RFQ out
   (to several suppliers → compare replies → purchase order → purchase voucher on receipt).
8. [ ] Documents: upload/photo, stored in DigitalOcean Spaces (private, signed URLs), linked to party/voucher,
   search, expiry reminders; AI reads supplier bills into a DRAFT purchase voucher (code recomputes totals).
   Reuse app/ai/bill_photo.py (kind=purchase already detected; extend the schema with GSTIN, HSN, tax lines).

Phase 3 — customers, new business, channels
9. [ ] Customer 360 (contacts, quotes, invoices, payments, chats, documents, segments); reuse growth engines.
10. [ ] Lead inbox: WhatsApp, Facebook/Instagram messages + comments, Google Business Profile, IndiaMART
    (CRM API), JustDial (email), website form; instant reply, assign, follow-ups, quote, won/lost; notifications.
11. [ ] Social: scheduled posts (FB/IG/Google), Promote reuse, campaign results.

Phase 4 — agents
12. [ ] Agent framework: per-business autonomy settings page, action queue (draft → approved → done), activity
    log, daily brief. Agents: Sales (replies, quotes, follow-ups), Stock (reorder suggestions, supplier RFQs),
    Accounts (invoices, reminders, bank entries, month-end checks), Documents (read + file), Marketing (posts,
    campaigns). Tests prove the "always approval" list can't be bypassed.

Phase 5 — compliance + polish
13. [ ] E-invoice (IRN) + e-way bill via a GST Suvidha Provider (founder picks GSP + contract), bank statement
    import + reconciliation, TDS/TCS basics, audit trail report (Companies Act edit log).
14. [ ] Security review, load test, backups/restore rehearsal, help articles, native-speaker review.

Founder items for this plan: SMS provider + DLT registration (sender ID + OTP template), email sending domain,
Google OAuth client (console.cloud.google.com, redirect https://<app>/login/google/callback), DO Spaces bucket,
GSP choice (phase 5), CA review of reports/GST outputs before launch, new prices.
Parked (not in plan): tradesman referral club, nearby-prospect finder, demo days, Boost ads, delivery tracking.

## Weeks 5–6 plan (tick items off; resume from the first unticked one)
Order matters: each step has tests before the next starts. Keep new text in strings.py (4 languages).
1. [x] Plans + usage limits — `app/billing/plans.py` (trial=Pro limits; basic 50 reminders+bills/mo; pro 100 + 20
   broadcasts; clinic 1000), `UsageCounter(business_id, month, kind, count)`; enforce in `actions.send_payment_reminder`
   and bill sending; owner told when 80% / 100% used; command `plan` shows usage.
2. [x] Billing (UPI Autopay) — provider interface `app/billing/provider.py`, Razorpay impl (subscriptions API,
   webhook `/webhooks/razorpay`, HMAC-SHA256 of raw body with webhook secret, header X-Razorpay-Signature).
   `Subscription` model. Trial-end nudges day 11/13/14 via tick (annual plan offered first). Grace 3 days, then
   read-only (records viewable, no reminders/bills). Commands `upgrade`, `pay`, `buy 100` (top-up ₹50 → `plans.add_extra`;
   limit texts already mention it).
3. [x] Founder console on WhatsApp — router sends FOUNDER_WA_ID to `app/founder/`. `Approval` queue (refund,
   discount, partner, other) created by support tickets needing founder; commands `approvals`, `approve <id>`,
   `reject <id> <reason>`, `ticket <id>`, `pause <business_id>` (kill switch). Daily brief 9 am IST: signups,
   active, trials ending, paying, MRR, open tickets, low ratings, failed jobs.
4. [x] Wholesale pack — `order <retailer>: item qty x price` (bill + credit; HOLD if over credit limit → owner
   approves with button), dues by retailer (exists), `pricelist` saved text + broadcast to opted-in contacts
   (marketing template `price_list`, counts against broadcast limit, opt-out line).
5. [x] Basic lead engine — `Lead` model; `lead <name> <phone> <note>`, `leads`, follow-up via schedule engine;
   lead → customer conversion. (Channel capture from ads/IG comes in weeks 7–10.)
6. [x] Security review — run /security-review, bandit, pip-audit; write SECURITY.md checklist (auth on every
   endpoint, tenant scoping, secrets, rate limits on webhooks, PII in logs, DPDP consent records).

## Weeks 7–8 plan: margin + growth (approved 2026-12-11; tick off, resume from first unticked)
Cost basis (recheck Meta rate card before launch): marketing template ~₹0.80, utility ~₹0.12, reply inside the
customer's 24 h window free. Goal: bigger limits at the same price; worst case Basic ~₹30, Pro ~₹100 a month.
1. [x] Limits v2 — basic: 150 reminders+bills, 0 pushes, 200 AI+voice; pro/trial: 300, 50 pushes, 500;
   clinic: 1000, 0, 500. Broadcast pack `buy offers` = 100 pushes for ₹100 (top-up `Subscription.counter`).
   Update strings, help article 09, upgrade lines.
2. [x] Price list on request — `Business.code` (short, unique); anyone sends `PRICE <code>` → free reply with the
   list (inside their window); unknown number → asked "get price updates?" Yes = real opt-in (source
   customer_request) + Lead(source=pricelist) + owner told. Owner gets link `wa.me/<WA_DISPLAY_NUMBER>?text=PRICE+code`
   and printable page `GET /shop/{code}` (QR). Settings WA_DISPLAY_NUMBER, PUBLIC_BASE_URL.
3. [x] AI cost — `AI_INTERPRET_MODEL` (default claude-haiku-5-5, no server-side fallbacks on Haiku) vs `AI_MODEL`
   (support, Opus 5.5). Meter every call: tokens × price → UsageCounter kind `ai_cost` (paise×100).
   `app/scripts/ai_eval.py`: labelled owner messages, accuracy + cost per model. Run it live before launch.
4. [x] Cost per business — `app/billing/costs.py` estimate (templates by category from MessageLog, AI metered,
   voice); founder brief line "est. cost / revenue this month" + top spenders; founder command `cost <business>`.
5. [x] Hardening — Alembic baseline migration (+ CLAUDE.md how-to); purge MessageLog bodies older than 180 days
   (tick, daily); simulator end-to-end run; fix whatever breaks.

## Weeks 9–13 plan: owner web app + WhatsApp (approved 2026-12-11; tick off, resume from first unticked)
Decision: the owner works mainly in a **web app** (PWA: installable from the browser, no Play Store, fast on cheap
Android phones). WhatsApp stays for customer messages (reminders, bills, pay links), promotions/price lists to
opted-in customers, customer enquiries, and quick chat/voice entries for owners who prefer them. The web app calls
the SAME engines (`app/engines/`, `app/billing/`, `money.py`): no business logic in web handlers, all invariants apply.
Tech: server-rendered Jinja2 templates + HTMX (vendored file in `app/web/static/`, no CDN, no JS build step), one
small mobile-first CSS file, pages < 100 KB. Package `app/web/`. Web text in 4 languages (`app/web/strings.py` or
strings.py), language picked from Business.language with a switcher.
1. [x] Foundation + login — `app/web/` router, base layout, PWA manifest + service worker (offline shell only, never
   cache customer data). Login: phone -> 6-digit code sent by WhatsApp AUTHENTICATION template `login_code`
   (code hashed, 5 min expiry, 5 tries, rate limit per phone and IP) -> `WebSession` (random token, HttpOnly + Secure
   + SameSite=Lax cookie, 30-day expiry, logout, logout-all). CSRF token on every POST. Security headers (CSP without
   inline script, X-Frame-Options DENY). Tests for tenant isolation: a session only ever sees its own business_id.
2. [x] Dashboard + customers — home: total due, overdue by age (0–30/31–60/60+), collected today/this month, promises
   due; customer list with search + sort by due; customer page: ledger, balance, add credit/payment (confirm dialog),
   undo last (reversal row), send reminder (same `actions.send_payment_reminder`, same limits/quiet hours), edit
   phone/consent shown read-only with source.
3. [x] Bills, price list, leads — create bill (items, totals in code), view/download PDF, send on WhatsApp; price
   list edit + shop QR/link + "send to opted-in customers" (confirm, count, cost shown); leads list/add/follow/won/lost.
4. [x] Plan, billing, settings — usage meters, upgrade/annual/top-ups via `billing.service`, payment history,
   shop details, language, reminder tone, quiet-hours notice; privacy notice page + data export (CSV) for the owner.
5. [x] Staff — `StaffUser(business_id, phone, name, role)`: owner invites by phone (counts against plan.staff);
   staff can add entries/bills and send reminders; only owner sees reports, billing, settings, undo, staff list.
   Every web action logged with who did it.
6. [x] Founder admin web — `/admin`: businesses, MRR, cost vs revenue, approvals, tickets, pause/resume. Founder
   login = FOUNDER_WA_ID + code + separate PIN (`FOUNDER_PIN_HASH` secret).
7. [x] Hardening — /security-review, bandit, pip-audit, CSP check, slow-phone test (throttled), accessibility basics,
   simulator + web end-to-end tests, SECURITY.md endpoint table updated, help articles for the web app.

## Weeks 14–16 plan: Promote (approved 2026-12-11; starts after web-app items 1–3; tick off in order)
Positioning: BizSaathi is the owner's money manager (collections, bookkeeping, dashboard). Meta's free Business AI
(WhatsApp Business app, India, May 2026) already answers customers, shows catalogues, takes leads/appointments: do
NOT build a competing customer chatbot. Promote = one tap from today's offer to poster/video/post, then show which
customers came and paid. Rules: owner previews and approves every post and every rupee; offers only to opted-in
customers; no false or unverifiable claims (ASCI code: "lowest price", "best in city" only if the owner confirms it is
true); AI writes text only (no prices/discount maths: amounts come from the owner's input via money.py).
1. [x] Posters + short videos — web page "Promote": pick products/offer, AI drafts text in the owner's language
   (en/hi/ta/te, editable), poster from built-in templates (Pillow; Indic TTF font bundled) and a 15–30 s template
   video (ffmpeg slideshow: photos + text + licence-free music bundled in repo), 9:16 and 1:1. Owner photos stored per
   business (Cloud Storage, private, signed URLs). Cost metered (AI text into ai_cost).
2. [x] Share — send to opted-in customers (existing marketing template + broadcast limit, confirm with count and
   cost), download for WhatsApp Status/Channels (no API: manual), post to Facebook Page + Instagram via the owner's
   connected account (Meta Graph API, OAuth, tokens encrypted in Secret Manager/DB with KMS; needs Meta app review),
   YouTube Shorts later.
3. [x] Results — each promotion gets a code/link (`PRICE <code>`-style or tracked wa.me text); count enquiries, new
   customers, and payments in the next 14 days; show on dashboard; "what worked" tip in the weekly summary.
4. [ ] Boost (later, needs founder decision + ⚖️ legal check) — Click-to-WhatsApp ad from the OWNER's own Meta ad
   account; owner sets and approves budget; BizSaathi never pays or holds ad money.
Not planned: AI-generated video from scratch (rupees per few seconds; only as a paid add-on if owners ask).
