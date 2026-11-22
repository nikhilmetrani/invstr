from pathlib import Path

from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from alembic import command

_BACKEND_DIR = Path(__file__).resolve().parent.parent


BUSY_TIMEOUT_MS = 5000  # scheduler and API write concurrently; wait for the lock, don't fail


def make_engine(db_path: str) -> Engine:
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        cur.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def upgrade_to(engine: Engine, revision: str = "head") -> None:
    cfg = AlembicConfig(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    with engine.connect() as conn:
        # pysqlite only opens a transaction before DML, so DDL would autocommit and a failed
        # migration could not be retried. Take over transaction control: isolation_level=None
        # plus an explicit BEGIN makes the whole migration (DDL included) atomic. Also, SQLite
        # cannot rebuild a referenced table with FKs enforced, and that pragma is a no-op
        # inside a transaction, so switch it off first. Migrations that rebuild tables run
        # foreign_key_check themselves before committing.
        raw = conn.connection.driver_connection
        saved = raw.isolation_level
        raw.isolation_level = None
        try:
            raw.execute("PRAGMA foreign_keys=OFF")
            raw.execute("BEGIN")
            with conn.begin():
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, revision)
        finally:
            if raw.in_transaction:
                raw.execute("ROLLBACK")
            raw.execute("PRAGMA foreign_keys=ON")
            raw.isolation_level = saved


def init_db(engine: Engine) -> None:
    upgrade_to(engine)
