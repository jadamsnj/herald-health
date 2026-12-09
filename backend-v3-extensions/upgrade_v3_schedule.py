"""Idempotent Herald Health v3.0 migration adding clinic_appointments without reseeding."""
import asyncio

from models import engine
from schedule_sync import ClinicAppointment


async def upgrade():
    async with engine.begin() as conn:
        await conn.run_sync(ClinicAppointment.__table__.create, checkfirst=True)
    await engine.dispose()
    print("Herald Health v3.0 clinic_appointments table ready.")


if __name__ == "__main__":
    asyncio.run(upgrade())
