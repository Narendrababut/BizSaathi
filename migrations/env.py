"""Alembic environment: uses the app's engine settings and models (app.models registers every table)."""

from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401 - registers the tables on Base.metadata
from app.config import get_settings
from app.db import Base

target_metadata = Base.metadata


def _url() -> str:
    return context.config.attributes.get("url") or get_settings().database_url


def run_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True,
                      user_module_prefix="app.models.", render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as conn:
        # batch mode lets ALTER TABLE work on SQLite too (dev/tests)
        context.configure(connection=conn, target_metadata=target_metadata, user_module_prefix="app.models.",
                          render_as_batch=True, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
