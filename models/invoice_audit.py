from datetime import date,datetime, timezone

from sqlalchemy import (
    String,
    Text,
    Date,
    DateTime,
    Numeric,
    Integer,
    ForeignKey,
    JSON
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class InvoiceAudit(Base):
    __tablename__ = "invoice_audit"

    invoice_id: Mapped[str] = mapped_column(
        String(36), primary_key=True
    )

    file_path: Mapped[str] = mapped_column(String(512))
    file_checksum: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False
    )

    extraction_method: Mapped[str | None] = mapped_column(String(32))
    raw_extracted_text: Mapped[str | None] = mapped_column(Text)
    translated_text: Mapped[str | None] = mapped_column(Text)

    source_language: Mapped[str | None] = mapped_column(String(8))
    translation_confidence: Mapped[float | None] = mapped_column(
        Numeric(4, 3)
    )

    invoice_number: Mapped[str | None] = mapped_column(String(64))
    vendor_name: Mapped[str | None] = mapped_column(String(255))
    po_number: Mapped[str | None] = mapped_column(String(64))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str | None] = mapped_column(String(3))
    total_amount: Mapped[float | None] = mapped_column(
        Numeric(14, 2)
    )

    validation_status: Mapped[str | None] = mapped_column(String(32))
    recommendation: Mapped[str | None] = mapped_column(String(32))

    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_review"
    )
    review_decision: Mapped[str | None] = mapped_column(String(32))
    review_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    review_iteration: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )

    extracted_raw: Mapped[dict | None] = mapped_column(JSON)
    audit_report: Mapped[dict | None] = mapped_column(JSON)

    thread_id: Mapped[str | None] = mapped_column(String(128))

    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    line_items: Mapped[list["InvoiceLineItem"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan"
    )
    discrepancies: Mapped[list["InvoiceDiscrepancy"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan"
    )


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )

    invoice_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("invoice_audit.invoice_id"),
        nullable=False,
        index=True
    )

    line_number: Mapped[int | None] = mapped_column(Integer)
    item_code: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)

    quantity: Mapped[float | None] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[float | None] = mapped_column(Numeric(14, 4))
    line_total: Mapped[float | None] = mapped_column(Numeric(14, 2))

    invoice: Mapped["InvoiceAudit"] = relationship(
        back_populates="line_items"
    )


class InvoiceDiscrepancy(Base):
    __tablename__ = "invoice_discrepancies"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    invoice_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("invoice_audit.invoice_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    field_name: Mapped[str] = mapped_column(String(128), nullable=False)
    discrepancy_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actual_value: Mapped[str | None] = mapped_column(Text)
    expected_value: Mapped[str | None] = mapped_column(Text)
    deviation: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="high")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")

    invoice: Mapped["InvoiceAudit"] = relationship(back_populates="discrepancies")
