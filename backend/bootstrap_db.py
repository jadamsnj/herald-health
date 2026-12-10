"""First deploy only: create the app's own database login and database from the RDS master login.

Runs as the db_bootstrap ECS task (deploy/terraform). Reads DB_HOST, DB_MASTER_USER, DB_MASTER_PASSWORD,
DB_MASTER_DATABASE and DATABASE_URL (the app's URL, whose user, password and database it creates).
Safe to re-run: an existing role gets its password reset to the one in DATABASE_URL. Prints no secret.
"""
import asyncio
import os
import re
import sys
from urllib.parse import unquote, urlsplit

import asyncpg

NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def target():
    url = urlsplit(os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1))
    user, password, database = unquote(url.username or ""), unquote(url.password or ""), url.path.lstrip("/")
    if not (NAME.match(user) and NAME.match(database) and password):
        raise SystemExit("DATABASE_URL needs a lower-case user, a password and a lower-case database name.")
    return user, password, database


async def main() -> int:
    user, password, database = target()
    master = await asyncpg.connect(host=os.environ["DB_HOST"], port=5432, user=os.environ["DB_MASTER_USER"],
                                   password=os.environ["DB_MASTER_PASSWORD"],
                                   database=os.getenv("DB_MASTER_DATABASE", "postgres"), ssl="require")
    try:
        quoted = "'" + password.replace("'", "''") + "'"
        if await master.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", user):
            await master.execute(f'ALTER ROLE "{user}" WITH LOGIN PASSWORD {quoted}')
            print(f"Role {user} existed; password set from DATABASE_URL.")
        else:
            await master.execute(f'CREATE ROLE "{user}" WITH LOGIN PASSWORD {quoted}')
            print(f"Created role {user}.")
        await master.execute(f'GRANT "{user}" TO CURRENT_USER')  # RDS master must be a member to own-assign
        if await master.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", database):
            print(f"Database {database} already exists.")
        else:
            await master.execute(f'CREATE DATABASE "{database}" OWNER "{user}"')
            print(f"Created database {database} owned by {user}.")
        await master.execute(f'REVOKE ALL ON DATABASE "{database}" FROM PUBLIC')
    finally:
        await master.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
