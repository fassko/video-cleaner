"""SQLite persistence for project metadata (SQLAlchemy Core, no ORM needed for this scale)."""
from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from typing import Iterator, Optional

from sqlalchemy import (
    Column, DateTime, Float, String, Table, MetaData, create_engine, select, insert, update, delete
)
from sqlalchemy.engine import Engine

from app.config import settings

metadata = MetaData()

projects_table = Table(
    "projects",
    metadata,
    Column("id", String, primary_key=True),
    Column("original_filename", String, nullable=False),
    Column("file_path", String, nullable=True),
    Column("duration", Float, nullable=True),
    Column("status", String, nullable=False, default="uploaded"),
    Column("language", String, nullable=True),
    Column("whisper_model", String, nullable=True),
    Column("created_at", DateTime, nullable=False),
    Column("updated_at", DateTime, nullable=False),
    Column("export_path", String, nullable=True),
    Column("error", String, nullable=True),
)

_engine: Optional[Engine] = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(f"sqlite:///{settings.DATABASE_PATH}", future=True)
        metadata.create_all(_engine)
    return _engine


@contextmanager
def get_conn() -> Iterator:
    engine = get_engine()
    with engine.begin() as conn:
        yield conn


def create_project(project_id: str, original_filename: str) -> dict:
    now = dt.datetime.utcnow()
    row = {
        "id": project_id,
        "original_filename": original_filename,
        "file_path": None,
        "duration": None,
        "status": "created",
        "language": None,
        "whisper_model": settings.WHISPER_MODEL,
        "created_at": now,
        "updated_at": now,
        "export_path": None,
        "error": None,
    }
    with get_conn() as conn:
        conn.execute(insert(projects_table).values(**row))
    return row


def update_project(project_id: str, **fields) -> None:
    fields["updated_at"] = dt.datetime.utcnow()
    with get_conn() as conn:
        conn.execute(
            update(projects_table).where(projects_table.c.id == project_id).values(**fields)
        )


def get_project(project_id: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            select(projects_table).where(projects_table.c.id == project_id)
        ).mappings().first()
        return dict(row) if row else None


def list_projects() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(select(projects_table).order_by(projects_table.c.created_at.desc())).mappings().all()
        return [dict(r) for r in rows]


def delete_project(project_id: str) -> None:
    with get_conn() as conn:
        conn.execute(delete(projects_table).where(projects_table.c.id == project_id))
