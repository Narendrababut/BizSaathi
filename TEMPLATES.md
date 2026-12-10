# WhatsApp message templates to submit to Meta

Submit these in WhatsApp Manager → Message templates. The names and variable order must match
`app/bot/templates.py` exactly. Language: English first. Hindi, Tamil and Telugu versions come in week 4.
Approval usually takes minutes to a day. Replace `<domain>` with the production URL (Cloud Run URL or your domain).

## payment_reminder (Utility)
Body:
> Namaste {{1}}, this is a reminder from {{2}}. Your pending balance is {{3}}. Tap Pay now to pay by UPI. Reply STOP to stop these reminders.

Sample values: `Ramesh`, `Sri Lakshmi Stores`, `₹1,250`

Buttons (in this order):
1. Visit website: text `Pay now`, dynamic URL `https://<domain>/pay/{{1}}`, sample `https://<domain>/pay/abc123`
2. Quick reply: `I have paid`
3. Quick reply: `Will pay later`

## bill_document (Utility)
Header: Document
Body:
> Namaste {{1}}, here is your bill no. {{2}} from {{3}} for {{4}}. Reply STOP to stop bills on WhatsApp.

Sample values: `Ramesh`, `12`, `Sri Lakshmi Stores`, `₹300`

## owner_alert (Utility)
Body:
> BizSaathi update for your business: {{1}}

Sample value: `Ramesh promised to pay ₹500 by 13 Dec.`

Note: Meta may reject a template that is almost entirely one variable. If they do, split it into specific
templates (`owner_task_reminder`, `owner_daily_summary`, `owner_payment_claim`) and update
`Outbox.notify_owner`.
