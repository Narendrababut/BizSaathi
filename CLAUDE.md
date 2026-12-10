# BizSaathi — CLAUDE.md

WhatsApp-first AI business assistant for Indian small businesses (retail, wholesale, real estate,
clinics) at ₹100–200/month. Built by one founder with Claude Code. Read this file first; then read
only the files the task needs.

## Stack
- Python 3.12, FastAPI, SQLAlchemy 2.0 (SQLite locally/tests, Postgres on Cloud SQL in prod)
- WhatsApp Cloud API (Meta Graph API) via httpx
- Google Cloud, region asia-south1 (Mumbai): Cloud Run + Cloud SQL + Secret Manager, Terraform in `infra/`
- GitHub Actions: `ci.yml` (tests + lint + security scan on every PR), `deploy.yml` (main → staging
  automatically; production only via manual "Run workflow" = one-click promote / rollback by image tag)

## Commands
- Install: `python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"`
- Run: `.venv/Scripts/uvicorn app.main:app --reload`
- Test: `.venv/Scripts/pytest -q`
- Lint: `.venv/Scripts/ruff check .`
- Send test message: `.venv/Scripts/python -m app.scripts.send_test --to 91XXXXXXXXXX`

## File map
- `app/main.py` — FastAPI app, `/health`, mounts routers
- `app/config.py` — settings from env (see `.env.example`)
- `app/db.py`, `app/models.py` — engine/session; Business, Contact, MessageLog
- `app/money.py` — all money math (integer paise). Never compute amounts anywhere else.
- `app/whatsapp/signature.py` — X-Hub-Signature-256 check
- `app/whatsapp/webhook.py` — GET verify + POST inbound; idempotent on WhatsApp message id
- `app/whatsapp/client.py` — send text/template; dry-run (logs only) when no token is set
- `app/scripts/send_test.py` — week-1 "test message from a released build"

## Invariants (never break)
1. Money is integer paise, computed only in `app/money.py` with plain code. The AI never calculates
   totals, taxes or balances; it only reads results.
2. Every row of customer data carries `business_id`; every query filters by it. No cross-tenant reads.
3. Never message a contact without recorded opt-in (`Contact.opted_in_at`), except replies inside the
   24-hour window opened by that person's own message. Marketing needs approved templates + opt-out.
4. Agents never: send money, issue refunds, give medical diagnoses, or give investment/loan/tax-filing advice.
5. Webhook POSTs are rejected unless the signature verifies (when `WA_APP_SECRET` is set).
6. Inbound handling is idempotent: the same `wa_message_id` is processed once.
7. Fixed customer-facing text (bills, reminders, money messages) comes from checked templates, not live AI translation.
8. Secrets only from env / Secret Manager. Never commit `.env`.

## State (update at the end of each work session)
- 2026-12-10: Week 1 scaffold. Webhook, signature check, send client, models, CI/deploy workflows,
  Terraform skeleton, tests passing locally. Not yet deployed (no gcloud/Docker on dev machine).
- Next: create GCP project + GitHub repo and secrets; Meta business verification + WhatsApp number +
  templates; add Alembic before first prod data; then weeks 2–3 (onboarding agent, credit + schedule engines, retail pack).
