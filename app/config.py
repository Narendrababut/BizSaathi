from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_VERIFY_TOKEN = "dev-verify-token"  # nosec B105 - placeholder; production refuses to start with it
DEV_WEB_SECRET = "dev-web-secret-change-me"  # nosec B105 - placeholder; production refuses to start with it


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"  # dev | staging | pilot | production
    database_url: str = "sqlite:///./bizsaathi.db"

    # WhatsApp Cloud API
    wa_verify_token: str = DEV_VERIFY_TOKEN
    wa_app_secret: str = ""  # empty = signature check off (dev only)
    wa_access_token: str = ""  # empty = dry-run: messages are logged, not sent
    wa_phone_number_id: str = ""
    wa_graph_version: str = "v21.0"

    # AI. Claude via the Anthropic SDK (credentials: ANTHROPIC_API_KEY, or `ant auth login` locally).
    ai_enabled: bool = False
    ai_model: str = "claude-opus-5-5"  # support answers (rarer; quality matters most)
    # Interpreting free text into a command: high volume, simple task, our code re-checks the result.
    # ~40x cheaper than Opus. Run `python -m app.scripts.ai_eval` before launch; set to claude-opus-5-5 if it fails.
    ai_interpret_model: str = "claude-haiku-5-5"
    # Reading bill photos/scans: the cheap model first; if its answer looks wrong (no lines, lines it couldn't read,
    # or lines that don't add up to the written total) the retry model reads it again. Empty retry = no second try.
    # Free OCR of bill photos on our own server (app/engines/ocr.py) before any AI. False = photos go straight to AI.
    ocr_enabled: bool = True
    # Pictures for items: found on the web from the item's name when a purchase brings an item in without one
    # (engines/item_images.py). Brave Image Search when BRAVE_SEARCH_KEY is set (product photos), else Openverse
    # (free, no key, openly licensed photos: fewer product shots). False = never look.
    item_images_enabled: bool = True
    brave_search_key: str = ""
    ai_doc_model: str = "claude-haiku-5-5"
    # The shop assistant (/app/assistant, app/agent/): picks a tool for what the owner asked. Haiku keeps it cheap;
    # set claude-sonnet-5-5 if it picks the wrong tool too often.
    ai_agent_model: str = "claude-haiku-5-5"
    # Each shop switches its own AI features on in Settings (Business.ai_on). This is the value new shops start with.
    ai_shop_default: bool = False
    ai_doc_retry_model: str = "claude-sonnet-5-5"
    usd_inr: float = 86.0  # for cost tracking only
    # GSTIN lookup (engines/gst_lookup.py): legal name, trade name, address and status from the GST registry through
    # Cashfree Secure ID (https://www.cashfree.com/docs/api-reference/vrs/v2/gstin/verify-gstin). Empty id/secret =
    # only the free part (state + PAN from the GSTIN itself). GST_LOOKUP_SANDBOX=true uses Cashfree's test server.
    gst_lookup_client_id: str = ""
    gst_lookup_client_secret: str = ""
    gst_lookup_sandbox: bool = False
    # Voice notes: Sarvam speech-to-text (Indian languages). Empty = voice notes politely refused.
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    # Founder's WhatsApp number: gets refunds, complaints and hand-offs from the support agent.
    founder_wa_id: str = ""

    # Billing: Razorpay subscriptions (UPI Autopay) + payment links for top-ups. Empty key = dry run (no charge).
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""  # empty = /webhooks/razorpay refuses everything
    # Razorpay plan ids made in the dashboard: "basic_monthly=plan_X,basic_yearly=plan_Y,pro_monthly=..."
    razorpay_plans: str = ""

    # Public bits for links owners share: the BizSaathi WhatsApp number (digits, 91XXXXXXXXXX) and site address.
    wa_display_number: str = ""
    public_base_url: str = "http://localhost:8000"

    # Growth (engines/referrals.py, founder/growth.py): the paying-shops goal on /admin/growth and the Monday report,
    # and the reward for a shop that invites another shop: free days added once the invited shop first pays.
    # 0 days = invites are only counted. referral_reward_both = the invited shop gets the same days too.
    growth_goal: int = 250
    referral_reward_days: int = 30
    referral_reward_both: bool = True

    # Web app: key for login-code hashes and token encryption (32+ random chars; production refuses the default).
    web_secret: str = DEV_WEB_SECRET
    # Founder admin web: PIN hash "pbkdf2$<iterations>$<salt hex>$<hash hex>" (python -m app.scripts.pin_hash)
    founder_pin_hash: str = ""
    # Facebook/Instagram posting (Meta app; needs Meta app review). Empty = "connect" button hidden.
    meta_app_id: str = ""
    meta_app_secret: str = ""
    # BizSaathi's OWN Facebook Page + Instagram account (founder's social posts, app/founder/social.py).
    # Page token = long-lived Page access token (pages_manage_posts, pages_read_engagement, instagram_basic,
    # instagram_content_publish, instagram_manage_insights). Empty = posts are planned but not sent.
    meta_page_id: str = ""
    meta_page_token: str = ""
    meta_ig_id: str = ""
    # Shown on the landing page so visitors can follow BizSaathi (full https links, optional).
    social_instagram_url: str = ""
    social_facebook_url: str = ""
    social_youtube_url: str = ""

    # Login one-time codes. SMS: MSG91 (needs DLT-registered sender + OTP template). Empty key = dry-run (code logged).
    msg91_authkey: str = ""
    msg91_otp_template_id: str = ""
    # Email: SMTP (any provider: Zoho, Brevo, SES SMTP...). Empty host = dry-run (code logged).
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = "BizSaathi <no-reply@bizsaathi.in>"
    # Google sign-in (OAuth client "Web application"; redirect URI <PUBLIC_BASE_URL>/login/google/callback).
    google_client_id: str = ""
    google_client_secret: str = ""

    # BizSaathi's own contact, shown to owners as "Need help?" (login, More, privacy). Set on the host, not in
    # the repo. Phone: 10-digit mobile or 91XXXXXXXXXX. Empty = block hidden.
    support_email: str = ""
    support_phone: str = ""

    # Android app on Google Play (a Trusted Web Activity around this web app, see android/README.md).
    # /.well-known/assetlinks.json tells Chrome the app may open these pages full screen. ANDROID_CERT_SHA256 =
    # comma-separated SHA-256 fingerprints (AA:BB:...) of the keys the app is signed with: the upload key below
    # plus Google's "App signing key" from Play Console > Test and release > App integrity, added on the host.
    # These are public values, not secrets.
    android_package: str = "in.bizsaathi.app"
    android_cert_sha256: str = ("05:57:B5:9D:E4:35:A3:F4:E2:2B:67:C9:3B:C1:47:3E:97:AB:2B:B9:6A:D9:7F:3B:A1:46:CB:10:"
                                "02:9D:0B:AB")

    # Phone notifications (Web Push). Keys from `python -m app.scripts.vapid_keys`; empty = alerts button hidden.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:support@bizsaathi.in"

    # Shared secret Cloud Scheduler sends to POST /internal/tick (empty = tick endpoint disabled)
    tick_token: str = ""
    # Seconds between built-in scheduler runs (hosts without a 5-minute cron, e.g. DigitalOcean App Platform).
    # 0 = off: an external scheduler calls POST /internal/tick instead. Run ONE instance when this is on.
    tick_interval: int = 0
    # Header the host's front end sets to the visitor's IP (DigitalOcean App Platform: do-connecting-ip).
    # Empty = last X-Forwarded-For hop (Google Cloud Run). Only set it on a host that overwrites the header.
    client_ip_header: str = ""

    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        """Hosts hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the psycopg (v3) driver named."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def wa_dry_run(self) -> bool:
        return not (self.wa_access_token and self.wa_phone_number_id)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.env != "dev" and s.database_url.startswith("sqlite"):
        raise RuntimeError(f"DATABASE_URL is not set for env={s.env}: staging/production need the Postgres address "
                           "(DigitalOcean: attach the database component and set DATABASE_URL=${db.DATABASE_URL})")
    if s.env == "production" and (not s.wa_app_secret or s.wa_verify_token == DEV_VERIFY_TOKEN):
        raise RuntimeError("Production requires WA_APP_SECRET and a real WA_VERIFY_TOKEN")
    if s.env in ("pilot", "production") and (s.web_secret == DEV_WEB_SECRET or len(s.web_secret) < 32):
        raise RuntimeError(f"{s.env.capitalize()} requires WEB_SECRET (32+ random characters)")
    if s.razorpay_key_id and not s.razorpay_webhook_secret:
        raise RuntimeError("RAZORPAY_KEY_ID needs RAZORPAY_WEBHOOK_SECRET")
    return s
