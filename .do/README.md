# Hosting BizSaathi on DigitalOcean (Bangalore)

Layout:
- One managed PostgreSQL cluster `db-pgsql-blr1-00702` (BLR1) with three databases: `bizsaathi_staging`, `bizsaathi_pilot` and `bizsaathi_prod`.
  Kept separate from any other project's database.
- App `bizsaathi` = staging, https://whale-app-3nqe2.ondigitalocean.app ([staging.yaml](staging.yaml)) deploys every push to `main`.
- App `bizsaathi-pilot` ([pilot.yaml](pilot.yaml)) = real shops testing before launch, with its own database, so
  their bills never mix with test data and a bad push to `main` doesn't reach them. Deploys the `pilot` branch,
  moved by GitHub Actions → "Promote to pilot or production" (target `pilot`). Doesn't need WhatsApp keys.
- App `bizsaathi-prod` ([production.yaml](production.yaml)) deploys the `production` branch. GitHub Actions →
  "Promote to production" moves that branch to a SHA you've checked on staging (an older SHA = rollback).
- Each app runs ONE instance. The 5-minute scheduler (reminders, nudges, summaries) runs inside it
  (`TICK_INTERVAL=300`; App Platform cron jobs can't run more often than every 15 minutes).
- Database migrations run automatically when the container starts (Dockerfile).

## 1. Database cluster (control panel)
1. Create → Databases → PostgreSQL (newest version) → datacenter **Bangalore (BLR1)** → the smallest plan → name
   `bizsaathi-db` → Create (if DigitalOcean gives it another name, put that name in `cluster_name` in both .yaml files). Ready in ~5 minutes.
2. Tab **Users & Databases**: add databases `bizsaathi_staging` and `bizsaathi_prod`; add users
   `bizsaathi_staging` and `bizsaathi_prod`.
3. Give the users rights on their databases (Postgres 15+ needs this), on your PC in the BizSaathi folder:
   ```powershell
   $env:DO_ADMIN_URL = "<Overview → Connection details → Connection string (user doadmin)>"
   .venv\Scripts\python -m app.scripts.do_db_setup
   Remove-Item Env:DO_ADMIN_URL
   ```
   Expect two "OK" lines. (If the cluster's Trusted sources list is set, add your IP first, then remove it.)

## 2. Staging app
1. Create → App Platform → GitHub → authorize DigitalOcean for the repo `Narendrababut/BizSaathi`, branch `main`,
   region **Bangalore**. Accept the defaults and create.
2. App → **Settings → App Spec → Edit**: replace everything with [staging.yaml](staging.yaml) → Save. It redeploys.
3. App → Settings → component `web` → **Environment Variables** → add, ticking **Encrypt** for each:
   - `WEB_SECRET`: output of `.venv\Scripts\python -c "import secrets;print(secrets.token_urlsafe(32))"`
   - `FOUNDER_WA_ID`: your WhatsApp number, `91XXXXXXXXXX`
   - `FOUNDER_PIN_HASH`: output of `.venv\Scripts\python -m app.scripts.pin_hash`
4. Open `https://<app>.ondigitalocean.app/health` → shows `"status":"ok"`, then `/login`. Without WhatsApp keys staging
   runs in dry-run, and without SMS/email keys the sign-up and reset codes appear in the app's **Runtime Logs** (search `login code`).
   Optional encrypted vars for login: `MSG91_AUTHKEY`, `MSG91_OTP_TEMPLATE_ID` (SMS codes; needs DLT), `SMTP_HOST`,
   `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` (email codes), `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`
   (Google sign-in; redirect URI `https://<app>/login/google/callback`).
   BizSaathi's own contact (plain vars, keep them out of the repo): `SUPPORT_EMAIL`, `SUPPORT_PHONE` (10-digit
   mobile) -> "Need help?" on login, More and privacy pages. Email codes from a Gmail address: `SMTP_HOST=smtp.gmail.com`,
   `SMTP_PORT=587`, `SMTP_USER=<the Gmail address>`, `SMTP_PASSWORD=<a Google App Password, encrypted>` (needs
   2-Step Verification on that Google account; myaccount.google.com/apppasswords), `MAIL_FROM=BizSaathi <the same
   Gmail address>` (Gmail rewrites any other sender). Gmail allows about 500 emails a day: fine for staging and a pilot.
   Phone alerts for owners (optional): run `.venv\Scripts\python -m app.scripts.vapid_keys` ONCE and add both lines,
   `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY` (encrypted). Without them the "Alerts on this phone" card is hidden.
   Production gets its own pair; changing a pair later means owners turn alerts on again.

## 3. GitHub (once)
Repo Settings → Environments → `production` → Required reviewers: you. (Used by "Promote to production".)

## 4. Pilot app (real-time testing with real shops)
1. Control panel → the database cluster → **Users & Databases**: add database `bizsaathi_pilot` and user
   `bizsaathi_pilot`, then run step 1.3 again (expect an "OK" line for `bizsaathi_pilot`).
2. GitHub → Settings → Environments → New environment `pilot` → Required reviewers: you.
3. Actions → **Promote to pilot or production** → Run workflow → target `pilot`, SHA = the commit you checked on
   staging. This creates the `pilot` branch.
4. Create → App Platform → GitHub → `Narendrababut/BizSaathi`, branch `pilot`, region **Bangalore** → create, then
   Settings → App Spec → Edit → paste [pilot.yaml](pilot.yaml) → Save.
5. Encrypted variables: `WEB_SECRET` (a NEW one: pilot refuses to start without 32+ characters), `FOUNDER_WA_ID`,
   `FOUNDER_PIN_HASH`. Testers must get their sign-up codes for real, so add email codes (the Gmail `SMTP_*` and
   `MAIL_FROM` lines in step 2.4) or SMS codes (`MSG91_*`), plus `SUPPORT_EMAIL` / `SUPPORT_PHONE`. Optional: its
   own `VAPID_*` pair, `ANTHROPIC_API_KEY` with `AI_ENABLED=true`.
6. Open `https://<pilot-app>/health`, sign up yourself, then share the pilot URL with the test shops.
   New features reach them only when you promote a SHA again; an older SHA rolls back.

## 5. Production app (after Meta verification + WhatsApp number)
1. Create the app the same way, then paste [production.yaml](production.yaml) as its spec. It deploys the
   `production` branch, so first run Actions → **Promote to production** with the SHA you checked on staging.
2. Encrypted variables: `WEB_SECRET` (a NEW one, not staging's), `FOUNDER_WA_ID`, `FOUNDER_PIN_HASH`, and
   `WA_VERIFY_TOKEN`, `WA_APP_SECRET`, `WA_ACCESS_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_DISPLAY_NUMBER` (production
   refuses to start without the WhatsApp secret + verify token). Optional: `ANTHROPIC_API_KEY` with
   `AI_ENABLED=true`, `SARVAM_API_KEY`, `RAZORPAY_*`, `META_APP_ID`/`META_APP_SECRET`.
3. Meta webhook URL: `https://<prod-app>/webhooks/whatsapp`, verify token = `WA_VERIFY_TOKEN`.

Never put secret values in the yaml files or in git.
