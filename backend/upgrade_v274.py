"""Kept so older scripts and docs keep working: schema changes now go through Alembic (see migrate.py).

A database this script created before Alembic is adopted by the baseline revision on first run.
"""
import asyncio

from migrate import upgrade as _alembic_upgrade


async def upgrade():
    revision = await _alembic_upgrade()
    print(f"Herald Health schema upgrade complete (revision {revision}).")


if __name__ == "__main__":
    asyncio.run(upgrade())
