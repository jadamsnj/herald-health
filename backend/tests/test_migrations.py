"""Alembic: a fresh database reaches head and matches models.py; a database made before Alembic (by
create_all plus the old upgrade script) is adopted without losing rows; re-running is a no-op; and every
revision chains back to the baseline. Uses its own scratch database next to the test database."""
import os
import unittest

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

import migrate
from models import Base, engine


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class MigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        self.scratch = f"{engine.url.database}_migrations"
        self.url = engine.url.set(database=self.scratch).render_as_string(hide_password=False)
        admin = create_async_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
        async with admin.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{self.scratch}"'))
            await conn.execute(text(f'CREATE DATABASE "{self.scratch}"'))
        await admin.dispose()

    async def asyncTearDown(self):
        admin = create_async_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
        async with admin.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{self.scratch}" WITH (FORCE)'))
        await admin.dispose()

    async def test_fresh_database_reaches_head_and_matches_models(self):
        self.assertIsNone(await migrate.current(self.url))
        self.assertEqual(await migrate.upgrade(self.url), migrate.head())
        self.assertEqual(await migrate.drift(self.url), [])
        self.assertEqual(await migrate.upgrade(self.url), migrate.head())  # second run changes nothing

    async def test_pre_alembic_database_is_adopted_without_losing_rows(self):
        scratch = create_async_engine(self.url)
        async with scratch.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # Look like an older clinic network: newer tables and columns missing, real rows present.
            for statement in ("DROP TABLE forum_votes", "DROP TABLE forum_comments", "DROP TABLE forum_posts",
                              "ALTER TABLE patients DROP COLUMN enrollment", "ALTER TABLE patients DROP COLUMN preferred_language",
                              "ALTER TABLE lab_documents DROP COLUMN lab_name"):
                await conn.execute(text(statement))
            columns = (await conn.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'patients' AND is_nullable = 'NO' "
                "AND column_default IS NULL"))).scalars().all()
        await scratch.dispose()
        self.assertIsNone(await migrate.current(self.url))

        await self._insert_patient(columns)
        self.assertEqual(await migrate.upgrade(self.url), migrate.head())
        self.assertEqual(await migrate.drift(self.url), [])

        scratch = create_async_engine(self.url)
        async with scratch.connect() as conn:
            row = (await conn.execute(text("SELECT enrollment, preferred_language FROM patients WHERE id = 'pt_legacy'"))).one()
        await scratch.dispose()
        self.assertEqual(tuple(row), ("enrolled", "en"))

    async def test_revisions_chain_to_one_head(self):
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(migrate.config())
        self.assertEqual(len(script.get_heads()), 1)
        revisions = list(script.walk_revisions())
        self.assertEqual(revisions[-1].revision, "0001")
        self.assertIsNone(revisions[-1].down_revision)

    async def _insert_patient(self, required):
        """A synthetic patient row in the older shape: only its NOT NULL columns, written in plain SQL."""
        from models import Patient
        literals = {}
        for name in required:
            kind = Patient.__table__.c[name].type.__class__.__name__.upper()
            literals[name] = ("'pt_legacy'" if name == "id" else "'clinic_migration_validation'" if name == "clinic_id" else
                              "true" if "BOOL" in kind else "0" if kind in ("INTEGER", "FLOAT", "NUMERIC", "SMALLINTEGER") else
                              "now()" if "DATE" in kind or "TIME" in kind else "'[]'::jsonb" if "JSON" in kind else "'synthetic'")
        scratch = create_async_engine(self.url)
        async with scratch.begin() as conn:
            await conn.execute(text(f"INSERT INTO patients ({', '.join(literals)}) VALUES ({', '.join(literals.values())})"))
        await scratch.dispose()

if __name__ == "__main__":
    unittest.main()
