from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from database import SessionLocal, init_db
from models.erp import (
    PurchaseOrder as PurchaseOrderRow,
    PurchaseOrderLine as PurchaseOrderLineRow,
    SKU as SKURow,
    Vendor as VendorRow,
)


# Pydantic API response models are defined below. SQLAlchemy model classes
# are aliased here to prevent name collisions in repository queries.
class Vendor(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    vendor_id: str
    vendor_code: str
    vendor_name: str
    currency: str
    country: str | None = None
    active: bool


class SKU(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sku: str
    description: str
    unit_of_measure: str
    active: bool


class PurchaseOrderLine(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    po_number: str
    line_number: int
    sku: str
    description: str
    quantity: Decimal
    unit_price: Decimal
    currency: str


class PurchaseOrder(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    po_number: str
    vendor_id: str
    vendor_name: str
    order_date: date
    currency: str
    status: str
    line_items: list[PurchaseOrderLine] = []


class ERPRepository:
    def health_check(self) -> bool:
        try:
            with SessionLocal() as session:
                session.execute(select(1)).scalar_one()
            return True
        except Exception:
            return False

    def find_vendor(self, name: str) -> Vendor | None:
        with SessionLocal() as session:
            vendor = session.scalar(
                select(VendorRow).where(
                    VendorRow.vendor_name.ilike(f"%{name.strip()}%")
                ).order_by(VendorRow.vendor_name)
            )
            return Vendor.model_validate(vendor) if vendor else None

    def get_vendor(self, vendor_id: str) -> Vendor | None:
        with SessionLocal() as session:
            vendor = session.get(VendorRow, vendor_id)
            return Vendor.model_validate(vendor) if vendor else None

    def get_purchase_order(self, po_number: str) -> PurchaseOrder | None:
        with SessionLocal() as session:
            purchase_order = session.scalar(
                select(PurchaseOrderRow).where(
                    PurchaseOrderRow.po_number == po_number
                )
            )
            if not purchase_order:
                return None

            return PurchaseOrder.model_validate(purchase_order)

    def get_sku(self, sku_code: str) -> SKU | None:
        with SessionLocal() as session:
            sku = session.get(SKURow, sku_code)
            return SKU.model_validate(sku) if sku else None

    def get_skus(self, sku_codes: list[str]) -> list[SKU]:
        if not sku_codes:
            return []

        with SessionLocal() as session:
            skus = session.scalars(
                select(SKURow).where(SKURow.sku.in_(sku_codes))
            ).all()
            return [SKU.model_validate(sku) for sku in skus]


repository = ERPRepository()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Mock ERP API",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
def health() -> dict[str, bool]:
    healthy = repository.health_check()
    return {"status": healthy}


@app.get("/vendor/search", response_model=Vendor)
def search_vendor(name: str = Query(..., min_length=1)) -> Vendor:
    vendor = repository.find_vendor(name)
    if not vendor:
        raise HTTPException(status_code=404, detail=f"Vendor not found: {name}")
    return vendor


@app.get("/vendors/search", response_model=Vendor)
def search_vendor_plural(name: str = Query(..., min_length=1)) -> Vendor:
    return search_vendor(name)


@app.get("/vendor/{vendor_id}", response_model=Vendor)
def get_vendor(vendor_id: str) -> Vendor:
    vendor = repository.get_vendor(vendor_id)
    if not vendor:
        raise HTTPException(status_code=404, detail=f"Vendor not found: {vendor_id}")
    return vendor


@app.get("/vendors/{vendor_id}", response_model=Vendor)
def get_vendor_plural(vendor_id: str) -> Vendor:
    return get_vendor(vendor_id)


@app.get("/po/{po_number}", response_model=PurchaseOrder)
def get_purchase_order(po_number: str) -> PurchaseOrder:
    purchase_order = repository.get_purchase_order(po_number)
    if not purchase_order:
        raise HTTPException(status_code=404, detail=f"Purchase order not found: {po_number}")
    return purchase_order


@app.get("/purchase-orders/{po_number}", response_model=PurchaseOrder)
def get_purchase_order_plural(po_number: str) -> PurchaseOrder:
    return get_purchase_order(po_number)


@app.get("/sku/{sku_code}", response_model=SKU)
def get_sku(sku_code: str) -> SKU:
    sku = repository.get_sku(sku_code)
    if not sku:
        raise HTTPException(status_code=404, detail=f"SKU not found: {sku_code}")
    return sku


@app.get("/skus", response_model=list[SKU])
def get_skus(codes: str = Query(..., min_length=1)) -> list[SKU]:
    sku_codes = [code.strip() for code in codes.split(",") if code.strip()]
    return repository.get_skus(sku_codes)


@app.get("/vendors", response_model=list[Vendor])
def get_vendors() -> list[Vendor]:
    with SessionLocal() as session:
        vendors = session.scalars(select(VendorRow).order_by(VendorRow.vendor_id)).all()
        return [Vendor.model_validate(vendor) for vendor in vendors]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("mock_erp_server:app", host="0.0.0.0", port=8000, reload=True)
