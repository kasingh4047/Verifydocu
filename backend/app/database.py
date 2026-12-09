from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase

from app.config import Settings, get_settings


class Base(DeclarativeBase):
    pass


def create_database_engine(settings: Settings | None = None):
    # Wait up to 30 s for a write lock instead of SQLite's 5 s default: OCR jobs, uploads and
    # reviewer actions write to the same file, and a short wait surfaces as "database is locked".
    engine = create_engine((settings or get_settings()).database_url, connect_args={"timeout": 30})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    return engine
