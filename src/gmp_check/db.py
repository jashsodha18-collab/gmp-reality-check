"""Database access. Demo (synthetic) and Real data live in separate files.

Each database is stamped with its mode on creation, so synthetic rows can never be
written into the Real database, and a Real file can never be opened as Demo.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .models import Base, Meta

Mode = Literal["demo", "real"]
MODES: tuple[Mode, ...] = ("demo", "real")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
# GMP_DATA_DIR points a run at another data folder (e.g. a throwaway check) without
# touching the project's own databases.
DATA_DIR = Path(os.environ.get("GMP_DATA_DIR", PROJECT_ROOT / "data"))
REAL_DIR = DATA_DIR / "real"

# Source tags that mark synthetic rows. The Real database refuses them.
SYNTHETIC_SOURCE_PREFIXES = ("seed:", "fixture:")


class ModeMismatchError(RuntimeError):
    pass


@event.listens_for(Engine, "connect")
def _enable_sqlite_fk(dbapi_connection, _connection_record):
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA foreign_keys = ON")
    cur.close()


def default_db_path(mode: Mode) -> Path:
    return DATA_DIR / "demo.db" if mode == "demo" else REAL_DIR / "real.db"


def get_engine(db_path: Path | str, echo: bool = False) -> Engine:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(f"sqlite:///{db_path}", echo=echo, future=True)


def init_db(engine: Engine, mode: Mode) -> None:
    """Create tables and stamp the mode; refuse a database stamped with the other mode."""
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode!r}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        row = session.get(Meta, "mode")
        if row is None:
            session.add(Meta(key="mode", value=mode))
            session.commit()
        elif row.value != mode:
            raise ModeMismatchError(
                f"{engine.url.database} holds {row.value!r} data, not {mode!r}"
            )


def db_mode(session: Session) -> str | None:
    row = session.get(Meta, "mode")
    return row.value if row else None


def require_mode(session: Session, mode: Mode) -> None:
    found = db_mode(session)
    if found != mode:
        raise ModeMismatchError(f"this operation needs a {mode!r} database, got {found!r}")


def is_synthetic_source(source: str | None) -> bool:
    return bool(source) and source.startswith(SYNTHETIC_SOURCE_PREFIXES)


def get_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False, future=True)


def open_mode(mode: Mode, db_path: Path | str | None = None) -> sessionmaker[Session]:
    """Engine + init + session factory for one mode, at its default path unless given."""
    engine = get_engine(db_path or default_db_path(mode))
    init_db(engine, mode)
    return get_session_factory(engine)
