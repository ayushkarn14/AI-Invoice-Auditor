from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app_config import DATABASE_URL


def _database_url() -> str:
    if DATABASE_URL.startswith("sqlite:"):
        return DATABASE_URL
    return DATABASE_URL


engine = create_engine(
    _database_url(),
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite:") else {},
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False
)


class Base(DeclarativeBase):
    pass


def init_db():
    from sqlalchemy import text

    from models.processed_file import ProcessedFile
    from models.invoice_audit import InvoiceAudit, InvoiceLineItem, InvoiceDiscrepancy
    from models.erp import seed_erp_data
    from models.processing_event import ProcessingEvent

    if engine.dialect.name != "sqlite":
        with engine.begin() as connection:
            connection.execute(text("CREATE SCHEMA IF NOT EXISTS erp"))

    Base.metadata.create_all(bind=engine)

    # Seed ERP data through SQLAlchemy ORM, and make initialization idempotent.
    with SessionLocal.begin() as session:
        seed_erp_data(session)

    # SQLite does not alter existing tables through create_all(). Ensure
    # review columns exist when upgrading an earlier local database.
    if engine.dialect.name == "sqlite":
        with engine.begin() as connection:
            columns = {
                row[1]
                for row in connection.execute(
                    text("PRAGMA table_info(invoice_audit)")
                ).fetchall()
            }
            additions = {
                "review_status": "VARCHAR(32) NOT NULL DEFAULT 'pending_review'",
                "review_decision": "VARCHAR(32)",
                "review_notes": "TEXT",
                "reviewed_by": "VARCHAR(128)",
                "reviewed_at": "DATETIME",
                "review_iteration": "INTEGER NOT NULL DEFAULT 0",
                "audit_report": "JSON",
            }
            for name, definition in additions.items():
                if name not in columns:
                    connection.execute(
                        text(
                            f"ALTER TABLE invoice_audit "
                            f"ADD COLUMN {name} {definition}"
                        )
                    )
    else:
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE invoice_audit ADD COLUMN IF NOT EXISTS audit_report JSON"
            ))