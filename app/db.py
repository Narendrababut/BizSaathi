from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_url = get_settings().database_url
engine = create_engine(
    _url,
    connect_args={"check_same_thread": False} if _url.startswith("sqlite") else {},
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def init_db() -> None:
    """SQLite (dev, tests, simulator): create tables directly. Postgres (staging/prod): schema comes only from
    Alembic migrations (`alembic upgrade head`, run by the container before the app starts)."""
    from app import models  # noqa: F401

    if _url.startswith("sqlite"):
        Base.metadata.create_all(engine)
