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
