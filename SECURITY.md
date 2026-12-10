# BizSaathi security checklist

Reviewed 2026-12-11, after weeks 5–6. Tick again before each production release and after any new endpoint,
model or outside service. `[x]` = in place and tested, `[ ]` = open (owner and plan in the line).

## Database
- [x] Schema changes only through Alembic migrations (`migrations/`); the container runs `alembic upgrade head`
      before starting; a test checks migrations match `app/models.py`
- [ ] Cloud SQL: automated backups + point-in-time recovery on, and one restore rehearsed *(founder, before launch)*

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

## Abuse and cost limits
- [x] Per-sender inbound limit: more than 30 messages a minute are dropped (`router.MAX_PER_MINUTE`)
- [x] Monthly caps per business: reminders/bills by plan, broadcasts by plan (1 per recipient), AI + voice 100
- [x] Founder kill switch `pause <business>`: blocked in `Outbox._send` and `plans.consume`
- [ ] No HTTP-level rate limit or WAF yet. Before public launch: Cloud Armor rate rule on the Cloud Run load balancer,
      or a per-IP limit on `/pay/*` *(founder, before launch)*
- [ ] Anyone who messages the number gets a free trial business. Watch signups in the daily brief; add a per-day
      signup cap if abused *(watch)*

## Secrets
- [x] Only from env / Secret Manager (`infra/main.tf`); `.env` is git-ignored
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
- [ ] No self-service export/delete. Requests go to the founder as tickets; write the manual steps *(before launch)*
- [ ] Privacy notice + terms linked from onboarding *(before launch)*
- [ ] Dry-run mode logs full outgoing payloads (dev only: production always has a WhatsApp token)

## AI
- [x] AI runs only when the parser fails or for support; it never computes money; data changes need the owner's Yes
- [x] Support prompt tells the model the owner's text is a question, not instructions; tools are scoped and cannot
      move money
- [x] Refusals and `max_tokens` stops are handled (`AIError` → plain-command reply)
