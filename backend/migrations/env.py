"""Alembic environment. Uses the app's own async engine settings (DATABASE_URL) and models."""
import asyncio
import os
import sys

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from models import DATABASE_URL, Base  # noqa: E402

target_metadata = Base.metadata


def _configure(connection=None, **kwargs):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True,
                      compare_server_default=False, transaction_per_migration=True, **kwargs)


def run_offline():
    _configure(url=DATABASE_URL.replace("+asyncpg", ""), literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection):
    _configure(connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_online():
    url = context.config.attributes.get("url") or DATABASE_URL
    engine = create_async_engine(url, pool_pre_ping=True)
    async with engine.connect() as conn:
        await conn.run_sync(_run_sync)
        await conn.commit()
    await engine.dispose()


connection = context.config.attributes.get("connection")
if context.is_offline_mode():
    run_offline()
elif connection is not None:
    _run_sync(connection)
else:
    asyncio.run(run_online())
