"""One-time DigitalOcean database setup (see .do/README.md, step 3).

Postgres 15+ only lets a database's owner create tables in it, so the app users added in the control panel can't
run our migrations until they get rights on their own database. This gives bizsaathi_staging / bizsaathi_pilot /
bizsaathi_prod full rights on the database of the same name. Safe to run again.

Usage (PowerShell, on your own computer):
  $env:DO_ADMIN_URL = "<cluster Connection details -> Connection string, user doadmin>"
  .venv\\Scripts\\python -m app.scripts.do_db_setup
  Remove-Item Env:DO_ADMIN_URL
"""

import os

import psycopg
from psycopg import sql

NAMES = ("bizsaathi_staging", "bizsaathi_pilot", "bizsaathi_prod")


def main() -> None:
    url = os.environ.get("DO_ADMIN_URL", "")
    if not url.startswith(("postgresql://", "postgres://")):
        raise SystemExit("Set DO_ADMIN_URL to the doadmin connection string first (see the docstring).")
    for name in NAMES:
        try:
            with psycopg.connect(url, dbname=name, autocommit=True) as conn:
                who = sql.Identifier(name)
                conn.execute(sql.SQL("GRANT ALL PRIVILEGES ON DATABASE {} TO {}").format(who, who))
                conn.execute(sql.SQL("GRANT ALL ON SCHEMA public TO {}").format(who))
            print(f"OK: {name} can create its tables.")
        except psycopg.OperationalError as e:
            print(f"Skipped {name}: {str(e).splitlines()[0]} (create the database and user in the control panel)")
        except psycopg.errors.UndefinedObject:
            print(f"Skipped {name}: user {name} doesn't exist yet (add it under Users & Databases)")


if __name__ == "__main__":
    main()
