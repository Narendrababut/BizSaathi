"""The Alembic migrations must build exactly the schema in app/models.py. If this fails after a model change:
.venv/Scripts/alembic revision --autogenerate -m "what changed" (with DATABASE_URL pointing at an up-to-date db)."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from app import models  # noqa: F401
from app.db import Base


def test_migrations_match_models(tmp_path):
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = url
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    engine.dispose()
    assert diff == []
    command.downgrade(cfg, "base")  # and back down cleanly


def test_boolean_defaults_work_on_postgres():
    """Staging/production run Postgres, where a Boolean column can't default to the integer 0 or 1 (that failed the
    deploy of 3cfaa380e666): Boolean server defaults use sa.false() / sa.true()."""
    import re
    from pathlib import Path

    bad = [f.name for f in (Path(__file__).resolve().parents[1] / "migrations" / "versions").glob("*.py")
           if re.search(r"Boolean\(\)[^\n]*server_default=sa\.text\(['\"][01]['\"]\)", f.read_text(encoding="utf-8"))]
    assert bad == []
