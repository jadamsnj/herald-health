"""Add the outreach-attempt table to an existing Herald Health database without reseeding."""
import asyncio

from models import OutreachAttempt, engine


async def upgrade():
    async with engine.begin() as connection:
        await connection.run_sync(OutreachAttempt.__table__.create, checkfirst=True)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(upgrade())
