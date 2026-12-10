"""Async DB layer for service (Postgres): engine, session factory, Base, init_db.

Users / session-tokens / games. URL — config.DATABASE_URL (env AIDND_DATABASE_URL).
SQLAlchemy 2.0 async + asyncpg. Schema created via create_all (Alembic — later).

Key functions
-------------
Base : SQLAlchemy ORM declarative base for all model classes.
engine : AsyncIO PostgreSQL engine (create_async_engine) with NullPool.
SessionLocal : Async session factory bound to the engine.
init_db() -> None : Create all tables from models.metadata (idempotent).
get_session() -> AsyncIterator[AsyncSession] : FastAPI dependency yielding a DB session per request.
DbSession : Type alias (Annotated) for session dependency injection in route handlers.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from .. import config


class Base(DeclarativeBase):
    pass


# In pytest / explicit AIDND_NULL_POOL=1 use NullPool (no cross-event-loop handles);
# in prod use connection pooling with pre-ping so traffic bursts don't exhaust max_connections.
_USE_NULL_POOL = bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AIDND_NULL_POOL") == "1")
engine = (
    create_async_engine(config.DATABASE_URL, poolclass=NullPool)
    if _USE_NULL_POOL
    else create_async_engine(config.DATABASE_URL, pool_size=10, max_overflow=20, pool_pre_ping=True)
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
DB_READY: bool = False


async def init_db() -> None:
    """Create tables if they don't exist (idempotent)."""
    global DB_READY
    from . import models  # noqa: F401 — registers tables in Base.metadata
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    DB_READY = True


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: DB session per request."""
    async with SessionLocal() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_session)]   # type alias for dependency injection in route handlers
