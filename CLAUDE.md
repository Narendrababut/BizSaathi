# BizSaathi — CLAUDE.md

WhatsApp-first AI business assistant for Indian small businesses (retail, wholesale, real estate,
clinics) at ₹100–200/month. Built by one founder with Claude Code. Read this file first; then read
only the files the task needs.

## Stack
- Python 3.12, FastAPI, SQLAlchemy 2.0 (SQLite locally/tests, Postgres on Cloud SQL in prod)
- WhatsApp Cloud API (Meta Graph API) via httpx; fpdf2 for bill PDFs; segno for UPI QR codes
- AI: Claude (`anthropic` SDK, model from `AI_MODEL`, default claude-opus-5-5, server-side refusal fallbacks on);
  voice notes: Sarvam speech-to-text (`saaras:v4`). Both optional: with AI_ENABLED=false typed commands still work
- Google Cloud, region asia-south1 (Mumbai): Cloud Run + Cloud SQL + Secret Manager + Cloud Scheduler,
  Terraform in `infra/`
- GitHub Actions: `ci.yml` (tests + lint + security scan on every PR), `deploy.yml` (main → staging
  automatically; production only via manual "Run workflow" = one-click promote / rollback by image tag)

## Commands
- Install: `python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"`
- Run: `.venv/Scripts/uvicorn app.main:app --reload`
- Test: `.venv/Scripts/pytest -q` · Lint: `.venv/Scripts/ruff check .` · Scan: `.venv/Scripts/bandit -q -r app`
- **Simulator** (no Meta account needed): `.venv/Scripts/python -m app.scripts.chat`. Commands: `/as <num>`,
  `/b <button-id>`, `/card <name> <phone>`, `/tick +1d`. Uses simulator.db; PDFs go to sim_out/.
- Send test template: `.venv/Scripts/python -m app.scripts.send_test --to 91XXXXXXXXXX`
- Live AI check (needs `ant auth login` or ANTHROPIC_API_KEY; costs paise): `.venv/Scripts/python -m app.scripts.ai_smoke`
- Regenerate TEMPLATES.md after editing templates: `.venv/Scripts/python -m app.scripts.templates_md`
- Simulator extras: `/voice <words>` simulates a voice note; set AI_ENABLED=true in .env for AI fallback/support

## File map
- `app/main.py` — FastAPI app, `/health`; routers: webhook, `/pay/{token}`, `/internal/tick`
- `app/config.py` — settings from env (see `.env.example`)
- `app/models.py` — Business (tenant), Contact, LedgerEntry, Bill, PayLink, PaymentPromise, ScheduledJob, MessageLog
- `app/money.py` — all money math (integer paise), amount parsing, Indian formatting
- `app/dates.py` — IST when-phrase parsing ("kal 5", "20 dec", "in 3 days"), quiet hours 21:00–09:00
- `app/engines/credit.py` — contacts (resolve/create, phone normalize), ledger, balance, undo, FIFO ageing, dues
- `app/engines/schedule.py` — jobs table: schedule/cancel/claim (conditional UPDATE)/finish with retries
- `app/engines/bills.py` — create bill (unpaid → credit entry), render PDF
- `app/payments/upi.py` — upi:// URI, PayLink, `/pay/{token}` page with button + QR
- `app/bot/router.py` — Inbound parsing, record_inbound (idempotent), dispatch: customer buttons → owner → customer → onboarding
- `app/bot/onboarding.py` — 3 questions (type list, name, city) → 14-day trial
- `app/bot/commands.py` — owner text → Cmd dataclasses (pure, no DB). Add new commands here + HANDLERS in owner.py
- `app/bot/owner.py` — command handlers (`Ctx`), parser first then AI fallback, Yes/No confirmation for
  voice/AI changes (`Business.pending` kind confirm|pick), owner buttons (pick/ok/no/remind/confirm/deny/rate)
- `app/bot/customer.py` — `paid:`/`later:`/`promise:` buttons, STOP / START REMINDERS
- `app/bot/actions.py` — send_payment_reminder (consent, UPI, balance, quiet-hours checks)
- `app/bot/tick.py` — run due jobs + 8 pm daily summary (settles due promises)
- `app/bot/outbox.py` — ALL outbound goes here: logging, 24 h window check, templates, notify_owner fallback
- `app/bot/templates.py` + `TEMPLATES.md` — Meta templates per language (fixed text); `app/bot/packs.py` — packs + help per language
- `app/i18n.py` — script detection (hi/ta/te), Indic digits, `tr(key, lang)`; `app/bot/strings.py` — ALL bot texts, 4 languages
- `app/ai/claude.py` — ClaudeAI: `interpret()` (structured output intent) and `support()` (tool loop); `get_ai()`
- `app/ai/intent.py` — AI intent -> Cmd, re-parsing amounts/dates with our own code (AI never computes them)
- `app/ai/stt.py` — Sarvam speech-to-text; `get_stt()`
- `app/support/agent.py` — support agent: help library in system prompt, tools scoped to the business, tickets,
  ratings; `app/support/help/*.md` — help library (add articles here)
- `app/whatsapp/` — client (dry-run without token), signature check, webhook

## Invariants (never break)
1. Money is integer paise, computed only in plain code (`money.py`, `engines/`). AI never calculates amounts.
2. Every row of customer data carries `business_id`; every query filters by it. Button handlers check ownership.
3. Customers get messages only if `Contact.can_message` (number + opt-in + not opted out), via approved
   templates; free-form only inside the 24 h window (`Outbox.in_window`). Customer messages respect quiet hours.
4. Ledger is append-only; corrections are reversal rows (`undo`). Never update/delete ledger rows.
5. Agents never: send money, issue refunds, give medical diagnoses, or investment/loan/tax-filing advice.
6. Webhook POSTs need a valid signature (when `WA_APP_SECRET` set); `/internal/tick` needs `TICK_TOKEN`.
7. Inbound handling is idempotent on WhatsApp message id; scheduled jobs are claimed atomically.
8. Fixed customer-facing text comes from templates, not live AI translation. Secrets only from env/Secret Manager.
9. AI only runs when the deterministic parser fails, or for support questions. Anything from AI or a voice note
   that changes data is shown back and needs the owner's Yes. Customer messages never go to AI.
10. All bot text lives in `app/bot/strings.py` with en/hi/ta/te; add every new message in all four languages.
11. Support agent tools only read/act on the asking business; refunds/billing/complaints go to the founder as tickets.

## State (update at the end of each work session)
- 2026-12-10: Week 1 scaffold committed.
- 2026-12-10: Weeks 2–3 built: onboarding, credit engine, schedule engine, UPI pay links, promises, bills PDF,
  retail pack, daily summary, simulator. 70 tests pass. Commands are deterministic (English + Hinglish keywords).
- 2026-12-10: Week 4 built: Hindi/Tamil/Telugu (script detection, translated catalog + templates + help),
  voice notes via Sarvam with confirmation, AI fallback interpreter, support agent (help library, tools, tickets,
  founder alerts, ratings), failed-delivery alerts. 99 tests pass. AI not yet tried live (no credentials on dev machine).
- Not done yet: Alembic migrations (still `create_all`; add before first prod data), plan limits/billing
  (weeks 5–6), founder approval queue + daily brief (weeks 5–6; tickets and low ratings are stored for it), deploy (needs GCP + Meta setup).
- Translations in strings.py, packs.py HELP and templates.py are DRAFTS by Claude: native-speaker review before launch.
- Known gaps: owner_alert template may need splitting if Meta rejects it; bill PDFs print "Rs." (no ₹ glyph
  in built-in fonts; add a TTF font with Indic scripts in week 4); contact cards from the owner are treated as consent.
