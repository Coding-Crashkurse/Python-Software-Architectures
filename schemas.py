from datetime import datetime

from pydantic import BaseModel, Field


class ProductIn(BaseModel):
    sku: str
    name: str
    price: float
    specs: dict[str, str] | None = None


class ProductOut(ProductIn):
    pass


class StockIn(BaseModel):
    sku: str
    qty: int = Field(ge=0)


class Address(BaseModel):
    street: str
    zip: str
    city: str


class OrderItemIn(BaseModel):
    sku: str
    qty: int = Field(ge=1)


class OrderIn(BaseModel):
    customer_id: str
    items: list[OrderItemIn]
    shipping_address: Address | None = None


class AvailabilityView(BaseModel):
    sku: str
    available: int
    reserved: int
    updated_at: datetime


class OrderSummaryView(BaseModel):
    id: str
    status: str
    items: list[OrderItemIn]
    total_qty: int


class ProductView(BaseModel):
    sku: str
    name: str
    price: float
    specs: dict[str, str]
