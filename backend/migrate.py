"""Schema migrations (Alembic). Run before each release starts the new API:

    python migrate.py            # bring the database to the latest revision (same as: alembic upgrade head)
    python migrate.py --check    # exit 1 if the database and the models differ
    python migrate.py --current  # print the revision the database is at

New schema change: edit models.py, then `alembic revision --autogenerate -m "what changed"` against a
database at head, read the generated file, and commit it. Never edit a revision that has shipped.
"""
import argparse
import asyncio
import os
import sys

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK_ID = 7_274_2026  # one migration at a time, even if two release tasks start together


def config() -> Config:
    return Config(os.path.join(HERE, "alembic.ini"))


def _engine(url=None):
    from models import DATABASE_URL
    return create_async_engine(url or DATABASE_URL)


async def upgrade(url=None, revision: str = "head") -> str:
    cfg, engine = config(), _engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})

            def run(sync_conn):
                cfg.attributes["connection"] = sync_conn
                command.upgrade(cfg, revision)
                return MigrationContext.configure(sync_conn).get_current_revision()
            return await conn.run_sync(run)
    finally:
        await engine.dispose()


async def current(url=None):
    engine = _engine(url)
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(lambda c: MigrationContext.configure(c).get_current_revision())
    finally:
        await engine.dispose()


async def drift(url=None) -> list:
    """Differences between the database and models.py. Empty means they match."""
    from models import Base
    engine = _engine(url)
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(lambda c: compare_metadata(
                MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata))
    finally:
        await engine.dispose()


def head() -> str:
    return ScriptDirectory.from_config(config()).get_current_head()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--current", action="store_true")
    args = parser.parse_args(argv)
    if args.current:
        print(asyncio.run(current()) or "none (database predates Alembic or is empty)")
        return 0
    if args.check:
        rev, diffs = asyncio.run(current()), asyncio.run(drift())
        print(f"database at {rev or 'none'}, code head {head()}")
        for d in diffs:
            print("  differs:", d)
        return 0 if rev == head() and not diffs else 1
    print(f"Herald Health schema now at revision {asyncio.run(upgrade())}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
