"""Create the demo databases (Trident source, Meridian destination, Migration Studio)."""
import argparse
import sys

from ..config import get_settings
from ..sqlserver import ConnInfo, connect, quote_ident, run_script
from ..studio import master_conn

DEMO_DATABASES: dict[str, list[str]] = {
    "TridentERP": ["trident/01_schema.sql", "trident/02_seed.sql"],
    "MeridianERP": ["meridian/01_schema.sql", "meridian/02_reference.sql"],
}
STUDIO_SCHEMA = "studio/01_schema.sql"


def _exists(conn, name: str) -> bool:
    row = conn.cursor().execute("SELECT DB_ID(?)", name).fetchone()
    return row[0] is not None


def _drop(conn, name: str) -> None:
    q = quote_ident(name)
    conn.execute(f"ALTER DATABASE {q} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
    conn.execute(f"DROP DATABASE {q}")


def create_database_from_files(name: str, files: list[str], drop_existing: bool) -> None:
    """Create database `name` and run the given files (relative to settings.db_dir) in it."""
    s = get_settings()
    scripts = [(s.db_dir / f).read_text(encoding="utf-8") for f in files]
    master = master_conn()
    try:
        if _exists(master, name):
            if not drop_existing:
                raise RuntimeError(f"database {name} already exists")
            _drop(master, name)
        master.execute(f"CREATE DATABASE {quote_ident(name)}")
    finally:
        master.close()
    try:
        conn = connect(ConnInfo(s.sql_host, s.sql_port, name, s.sql_user, s.sql_password), autocommit=True)
        try:
            for script in scripts:
                run_script(conn, script)
        finally:
            conn.close()
    except BaseException:
        # Never leave a half-built database behind: the next start (--if-missing) would skip it.
        master = master_conn()
        try:
            if _exists(master, name):
                _drop(master, name)
        except Exception as drop_err:
            print(f"could not drop partially created database {name}: {drop_err}", file=sys.stderr)
        finally:
            master.close()
        raise


def init_demo_databases(
    if_missing: bool = True,
    names: dict[str, str] | None = None,
    studio_name: str | None = None,
) -> list[str]:
    """Create missing demo databases; returns the (actual) names created. Never drops MigrationStudio.

    `names` maps demo name -> actual database name; `studio_name` overrides settings.studio_db.
    """
    s = get_settings()
    names = names or {}
    studio = studio_name or s.studio_db
    created: list[str] = []
    master = master_conn()
    try:
        actual = {demo: names.get(demo, demo) for demo in DEMO_DATABASES}
        missing = {n: not _exists(master, n) for n in [*actual.values(), studio]}
    finally:
        master.close()
    for demo, files in DEMO_DATABASES.items():
        name = actual[demo]
        if missing[name] or not if_missing:
            create_database_from_files(name, files, drop_existing=not if_missing)
            created.append(name)
    if missing[studio] and (s.db_dir / STUDIO_SCHEMA).exists():
        create_database_from_files(studio, [STUDIO_SCHEMA], drop_existing=False)
        created.append(studio)
    return created


def reset_demo_databases(names: dict[str, str] | None = None) -> None:
    """Drop and recreate both demo ERPs. `names` maps demo name -> actual database name."""
    for demo, files in DEMO_DATABASES.items():
        create_database_from_files((names or {}).get(demo, demo), files, drop_existing=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Create demo databases")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--if-missing", action="store_true", help="create only what does not exist (default)")
    g.add_argument("--reset", action="store_true", help="drop and recreate TridentERP and MeridianERP")
    args = ap.parse_args(argv)
    if args.reset:
        reset_demo_databases()
        print("reset: TridentERP, MeridianERP", flush=True)
    else:
        created = init_demo_databases(if_missing=True)
        for n in created:
            print(f"created database {n}", flush=True)
        if not created:
            print("all databases already present", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
