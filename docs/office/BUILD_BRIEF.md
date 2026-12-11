# Build brief: BizSaathi Office (AI-run office for teams of 5–50)

Hand this file to Claude Code: "Read CLAUDE.md, then docs/office/BUILD_BRIEF.md, and build it step by step."
Source document (business view): "AI-supported office workflow for small and growing teams".

## Goal
Extend BizSaathi from a single owner to a whole office: staff with roles, AI agents that prepare work, a
follow-up engine, office-supplies procurement from vendors, HR and employee welfare, and owner-set approval
limits. WhatsApp first (buttons, voice notes); web pages come with the web app (CLAUDE.md, weeks 9–13).

## Non-negotiables (CLAUDE.md invariants apply to every line)
- Every new table has `business_id`; every query filters by it. Staff only see what their role allows.
- Money is integer paise via `money.py`. AI never computes amounts, totals, comparisons or limits.
- **No agent ever pays anyone.** Payments are recorded after a person pays.
- Anything from AI or voice that changes data is shown back and needs a Yes (`Business.pending` pattern).
- Customers and vendors get messages only with consent, via templates outside the 24 h window, not in quiet hours.
- All new text in `app/bot/strings.py` in en/hi/ta/te. New Meta templates listed in TEMPLATES.md.
- Ledger stays append-only. Every action logged with who did it (person id or agent name).
- Alembic migration for every model change; tests for every step before the next; `pytest`, `ruff`, `bandit` clean.

## Reuse (do not rebuild)
| Need | Existing code |
| --- | --- |
| Customers, ledger, dues, reminders | `app/engines/credit.py`, `app/bot/actions.py` |
| Bills, PDFs, UPI links | `app/engines/bills.py`, `app/payments/upi.py` |
| Leads and follow-ups | `app/engines/leads.py` |
| Scheduled work, retries, atomic claim | `app/engines/schedule.py`, `app/bot/tick.py` |
| All outbound messages | `app/bot/outbox.py` (window, templates, logging) |
| Text parsing, then AI fallback, then confirm | `app/bot/commands.py`, `app/bot/owner.py`, `app/ai/intent.py` |
| Voice notes | `app/ai/stt.py` |
| Plan limits and metering | `app/billing/plans.py` |

## Build in this order (each step: models + migration + engine + handlers + strings + tests)

1. **Staff and roles** — `StaffUser(business_id, wa_id, name, role, team, lead_id, active)`; roles
   owner | lead | sales | accounts | operations | hr. Owner adds/removes staff by message ("add staff Ravi 98… accounts").
   Router recognises staff numbers before customers. Role check helper used by every handler. Removal revokes
   access immediately. Counts against `plan.staff`.
2. **Approval limits and queue** — `ApprovalRule(business_id, role_or_staff_id, kind, limit_paise)` set ONLY by the
   owner ("limit operations 5000"). `OfficeApproval(business_id, kind, ref, amount_paise, requested_by, approver_id,
   status)`. Approve/Reject buttons; batch "approve all routine". Reminder after 24 h; escalation lead → owner.
   (Keep the founder `Approval` table separate.)
3. **Follow-up engine** — `FollowUp(business_id, owner_id, what, due_at, ref_kind, ref_id, status, escalation_level)`.
   Created by every module. 9 am per-person list with Done / Snooze / Note buttons; unanswered → owner brief;
   escalation reminder → second → lead → owner. Weekly done/missed/on-time per person.
4. **Coordinator agent** — routes each inbound staff message/file/voice note to a module; one morning message per
   person; evening summary; Friday report; "all clear" when nothing needs action. Task assignment: fixed owner →
   area/group → rotation (skip on leave) → least open tasks. "give to Ravi" reassigns and logs.
5. **Procurement and inventory** — `Item(min_qty, usual_qty, unit, category)`, `StockMove`, `Vendor(consent,
   approved)`, `PurchaseOrder` + lines, `Quote`. Low stock / staff request → combined draft → quote requests to
   2–3 approved vendors (template) → comparison computed in code → approval by owner-set limit → PO to vendor with
   Accept / New date / Can't supply buttons → delivery follow-ups (day before, chase if late) → receive and check
   → stock update → invoice matched to PO and delivery → "due to pay" list for accounts. Standing orders for
   recurring items. Asset register + AMC/renewal reminders (30/7/1 days). Vendor scorecard (on-time, price trend).
6. **Accounts additions** — expense from receipt photo (AI reads, person confirms, amount re-parsed by
   `money.py`), vendor due calendar, bank statement CSV import + matching (mismatches only to accounts), month-end
   CA pack (CSV/PDF), payroll draft from attendance + leave + advances (owner approves; a person pays).
7. **HR and welfare** — `Attendance` (WhatsApp check-in/out), `LeaveRequest` (balance, approval, calendar),
   `Advance`, onboarding/exit checklists (exit removes access), policy Q&A from an owner-uploaded rulebook,
   PF/ESI/PT date reminders. Welfare: birthday/anniversary reminders to owner with draft wish; weekly private
   signals (overdue tasks, late check-outs, no leave in 3+ months); monthly 3-question anonymous survey
   (store answers without staff id); grievance tickets (anonymous option, routed to owner or a named person if
   about the owner; AI never judges). Welfare data visible to owner/HR only; no health details beyond leave type.
8. **Rules in plain language + automation suggestions** — owner writes "if a vendor is 2 days late, tell me";
   AI maps it to a fixed set of trigger/condition/action types (no free code), shows it back, owner says Yes.
   Monthly: list tasks done by hand > 10 times and propose a rule for each.
9. **Web pages** (after web-app foundation, CLAUDE.md weeks 9–13 item 1): team tasks, approvals, stock, POs,
   vendors, attendance, leave, reports — same engines, no logic in web handlers.

## Done means
- Simulator script covers one full day for a 6-person office: enquiry → lead → quote; bill → reminder → payment;
  low stock → quotes → approval → PO → delivery → invoice → due-to-pay; leave request → approval; grievance;
  morning lists, evening summary, escalation of an ignored follow-up.
- Tenant-isolation tests: staff of business A never see B; sales cannot see HR/welfare data.
- CLAUDE.md file map and State updated; SECURITY.md lists new endpoints and data.

## Needs people, not code (cannot be rushed by coding speed)
Meta approval for new templates (vendor PO, quote request, staff lists), WhatsApp number setup, payment-gateway
and bank access, native-speaker review of hi/ta/te text, a pilot with one real office before wider launch.
