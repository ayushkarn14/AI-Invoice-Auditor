from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, Date, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, engine


ERP_SCHEMA = None if engine.dialect.name == "sqlite" else "erp"
TABLE_ARGS = {"schema": ERP_SCHEMA} if ERP_SCHEMA else {}
VENDOR_FK = "erp.vendors.vendor_id" if ERP_SCHEMA else "vendors.vendor_id"
PURCHASE_ORDER_FK = "erp.purchase_orders.po_number" if ERP_SCHEMA else "purchase_orders.po_number"
SKU_FK = "erp.skus.sku" if ERP_SCHEMA else "skus.sku"


class Vendor(Base):
    __tablename__ = "vendors"
    __table_args__ = TABLE_ARGS

    vendor_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    vendor_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    vendor_name: Mapped[str] = mapped_column(String(255), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    country: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    purchase_orders: Mapped[list["PurchaseOrder"]] = relationship(back_populates="vendor")


class SKU(Base):
    __tablename__ = "skus"
    __table_args__ = TABLE_ARGS

    sku: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = TABLE_ARGS

    po_number: Mapped[str] = mapped_column(String(64), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(
        String(64), ForeignKey(VENDOR_FK), nullable=False
    )
    vendor_name: Mapped[str] = mapped_column(String(255), nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")

    vendor: Mapped["Vendor"] = relationship(back_populates="purchase_orders")
    line_items: Mapped[list["PurchaseOrderLine"]] = relationship(
        back_populates="purchase_order", cascade="all, delete-orphan"
    )


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = TABLE_ARGS

    po_number: Mapped[str] = mapped_column(
        String(64),
        ForeignKey(PURCHASE_ORDER_FK),
        primary_key=True,
    )
    line_number: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(
        String(64), ForeignKey(SKU_FK), nullable=False
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="line_items")


VENDORS = (
    {"vendor_id": "VEND-001", "vendor_code": "VEND-001", "vendor_name": "Global Logistics Ltd", "currency": "USD", "country": "UK", "active": True},
    {"vendor_id": "VEND-002", "vendor_code": "VEND-002", "vendor_name": "BlueOcean Transport Co.", "currency": "USD", "country": "USA", "active": True},
    {"vendor_id": "VEND-003", "vendor_code": "VEND-003", "vendor_name": "Transporte Ibérico S.A.", "currency": "EUR", "country": "Spain", "active": True},
    {"vendor_id": "VEND-004", "vendor_code": "VEND-004", "vendor_name": "HafenLogistik GmbH", "currency": "EUR", "country": "Germany", "active": True},
    {"vendor_id": "VEND-005", "vendor_code": "VEND-005", "vendor_name": "SwiftMove Couriers", "currency": "USD", "country": "USA", "active": True},
    {"vendor_id": "VEND-006", "vendor_code": "VEND-006", "vendor_name": "OceanFreight Pvt Ltd", "currency": "INR", "country": "India", "active": True},
)

SKUS = (
    {"sku": "SKU-001", "description": "Pallet Wrapping Film", "unit_of_measure": "roll", "active": True},
    {"sku": "SKU-002", "description": "Industrial Gloves", "unit_of_measure": "pair", "active": True},
    {"sku": "SKU-003", "description": "Safety Helmets", "unit_of_measure": "piece", "active": True},
    {"sku": "SKU-101", "description": "Container Seals", "unit_of_measure": "piece", "active": True},
    {"sku": "SKU-201", "description": "Cajas de carton", "unit_of_measure": "box", "active": True},
    {"sku": "SKU-202", "description": "Etiquetas adhesivas", "unit_of_measure": "label", "active": True},
    {"sku": "SKU-301", "description": "Transportkisten", "unit_of_measure": "crate", "active": True},
    {"sku": "SKU-302", "description": "Sicherheitswesten", "unit_of_measure": "vest", "active": True},
    {"sku": "SKU-401", "description": "Fuel Surcharge", "unit_of_measure": "service", "active": True},
    {"sku": "SKU-402", "description": "Express Delivery Boxes", "unit_of_measure": "box", "active": True},
    {"sku": "SKU-501", "description": "Container Transport", "unit_of_measure": "service", "active": True},
)

PURCHASE_ORDERS = (
    {"po_number": "PO-1001", "vendor_id": "VEND-001", "vendor_name": "Global Logistics Ltd", "order_date": date(2026, 1, 1), "currency": "USD", "status": "OPEN"},
    {"po_number": "PO-1002", "vendor_id": "VEND-002", "vendor_name": "BlueOcean Transport Co.", "order_date": date(2026, 1, 2), "currency": "USD", "status": "OPEN"},
    {"po_number": "PO-1003", "vendor_id": "VEND-003", "vendor_name": "Transporte Ibérico S.A.", "order_date": date(2026, 1, 3), "currency": "EUR", "status": "OPEN"},
    {"po_number": "PO-1004", "vendor_id": "VEND-004", "vendor_name": "HafenLogistik GmbH", "order_date": date(2026, 1, 4), "currency": "EUR", "status": "OPEN"},
    {"po_number": "PO-1005", "vendor_id": "VEND-005", "vendor_name": "SwiftMove Couriers", "order_date": date(2026, 1, 5), "currency": "USD", "status": "OPEN"},
    {"po_number": "PO-1006", "vendor_id": "VEND-006", "vendor_name": "OceanFreight Pvt Ltd", "order_date": date(2026, 1, 6), "currency": "INR", "status": "OPEN"},
)

PURCHASE_ORDER_LINES = (
    {"po_number": "PO-1001", "line_number": 1, "sku": "SKU-001", "description": "Pallet Wrapping Film", "quantity": Decimal("50"), "unit_price": Decimal("12.00"), "currency": "USD"},
    {"po_number": "PO-1001", "line_number": 2, "sku": "SKU-002", "description": "Industrial Gloves", "quantity": Decimal("120"), "unit_price": Decimal("3.00"), "currency": "USD"},
    {"po_number": "PO-1001", "line_number": 3, "sku": "SKU-003", "description": "Safety Helmets", "quantity": Decimal("30"), "unit_price": Decimal("15.00"), "currency": "USD"},
    {"po_number": "PO-1002", "line_number": 1, "sku": "SKU-101", "description": "Container Seals", "quantity": Decimal("200"), "unit_price": Decimal("1.25"), "currency": "USD"},
    {"po_number": "PO-1003", "line_number": 1, "sku": "SKU-201", "description": "Cajas de carton", "quantity": Decimal("100"), "unit_price": Decimal("2.50"), "currency": "EUR"},
    {"po_number": "PO-1003", "line_number": 2, "sku": "SKU-202", "description": "Etiquetas adhesivas", "quantity": Decimal("300"), "unit_price": Decimal("0.30"), "currency": "EUR"},
    {"po_number": "PO-1004", "line_number": 1, "sku": "SKU-301", "description": "Transportkisten", "quantity": Decimal("40"), "unit_price": Decimal("25.00"), "currency": "EUR"},
    {"po_number": "PO-1004", "line_number": 2, "sku": "SKU-302", "description": "Sicherheitswesten", "quantity": Decimal("60"), "unit_price": Decimal("10.00"), "currency": "EUR"},
    {"po_number": "PO-1005", "line_number": 1, "sku": "SKU-401", "description": "Fuel Surcharge", "quantity": Decimal("1"), "unit_price": Decimal("120.00"), "currency": "USD"},
    {"po_number": "PO-1005", "line_number": 2, "sku": "SKU-402", "description": "Express Delivery Boxes", "quantity": Decimal("25"), "unit_price": Decimal("4.50"), "currency": "USD"},
    {"po_number": "PO-1006", "line_number": 1, "sku": "SKU-501", "description": "Container Transport", "quantity": Decimal("5"), "unit_price": Decimal("8000.00"), "currency": "INR"},
)


def seed_erp_data(session) -> None:
    """Insert or update all canonical ERP seed records."""
    for values in VENDORS:
        session.merge(Vendor(**values))
    for values in SKUS:
        session.merge(SKU(**values))
    for values in PURCHASE_ORDERS:
        session.merge(PurchaseOrder(**values))
    for values in PURCHASE_ORDER_LINES:
        session.merge(PurchaseOrderLine(**values))
