"""Hosting glue: database URL from the host, built-in scheduler."""

from app.config import Settings


def test_database_url_gets_psycopg_driver():
    for given in ("postgresql://u:p@db.example:25060/bizsaathi?sslmode=require",
                  "postgres://u:p@db.example:25060/bizsaathi?sslmode=require"):
        assert Settings(database_url=given).database_url == \
            "postgresql+psycopg://u:p@db.example:25060/bizsaathi?sslmode=require"
    assert Settings(database_url="postgresql+psycopg://x@/y").database_url == "postgresql+psycopg://x@/y"
    assert Settings(database_url="sqlite:///./t.db").database_url == "sqlite:///./t.db"


def test_builtin_tick_runs(db, monkeypatch, fake_wa):
    import app.ticker as ticker
    from app.models import Business, ScheduledJob, utcnow

    monkeypatch.setattr(ticker, "get_wa_client", lambda: fake_wa)
    b = Business(owner_wa_id="919800000009", name="Tick Shop", onboarding_step="done")
    db.add(b)
    db.flush()
    db.add(ScheduledJob(business_id=b.id, kind="owner_task", run_at=utcnow(), payload={"text": "call Ravi"}))
    db.commit()
    ticker.tick_once()
    db.expire_all()
    assert db.query(ScheduledJob).one().status == "done"
    assert any("call Ravi" in str(m) for _, m in fake_wa.sent)


def test_client_ip_header_on_digitalocean(monkeypatch):
    from starlette.requests import Request

    from app.config import get_settings
    from app.web.auth import _ip

    headers = [(b"x-forwarded-for", b"6.6.6.6, 10.0.0.1"), (b"do-connecting-ip", b"49.36.1.2")]
    req = Request({"type": "http", "headers": headers, "client": ("10.0.0.2", 1)})
    assert _ip(req) == "10.0.0.1"  # default: last proxy hop
    monkeypatch.setattr(get_settings(), "client_ip_header", "do-connecting-ip")
    assert _ip(req) == "49.36.1.2"
    req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4")], "client": ("10.0.0.2", 1)})
    assert _ip(req) == "1.2.3.4"  # header missing: fall back


def test_staging_refuses_sqlite(monkeypatch):
    import pytest

    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./x.db")
    try:
        with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
            get_settings()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
