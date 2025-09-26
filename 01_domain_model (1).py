
"""
01_domain_model.py
------------------
Simple FastAPI app with a Domain Model (entities/value objects). No services, no bus.
Single file for demo. Start: `python 01_domain_model.py` (Port 8001)
DEMO_DELAY env var controls step delay in seconds.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional
from uuid import uuid4
from datetime import datetime, timezone
import os, time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
import uvicorn

DELAY = float(os.getenv("DEMO_DELAY", "0.15"))
def step(msg: str):
    print(f"[STEP] {msg}")
    time.sleep(DELAY)

# Domain model
@dataclass
class OrderItem:
    sku: str
    qty: int

@dataclass
class Order:
    id: str
    customer_id: str
    items: List[OrderItem]
    status: str = "NEW"  # NEW|PAID|CANCELLED

    def total_qty(self) -> int:
        return sum(i.qty for i in self.items)

    def mark_paid(self):
        step("Order.mark_paid")
        if self.status != "NEW":
            raise ValueError("only NEW -> PAID allowed")
        self.status = "PAID"

    def cancel(self):
        step("Order.cancel")
        if self.status == "PAID":
            raise ValueError("paid order cannot be canceled")
        self.status = "CANCELLED"


@dataclass
class Product:
    sku: str
    name: str
    price: float
    specs: Dict[str, str] = field(default_factory=dict)


@dataclass
class InventoryItem:
    sku: str
    available: int = 0
    reserved: int = 0
    version: int = 0

    def increase(self, qty: int):
        step(f"Inventory.increase {self.sku} +{qty}")
        assert qty >= 0
        self.available += qty
        self.version += 1

    def reserve(self, qty: int):
        step(f"Inventory.reserve {self.sku} {qty}")
        assert qty >= 0
        if self.available < qty:
            raise ValueError("not enough stock")
        self.available -= qty
        self.reserved += qty
        self.version += 1

    def release(self, qty: int):
        step(f"Inventory.release {self.sku} {qty}")
        assert qty >= 0
        if self.reserved < qty:
            raise ValueError("not enough reserved")
        self.reserved -= qty
        self.available += qty
        self.version += 1

    def commit(self, qty: int):
        step(f"Inventory.commit {self.sku} {qty}")
        assert qty >= 0
        if self.reserved < qty:
            raise ValueError("not enough reserved")
        self.reserved -= qty
        self.version += 1

# State
PRODUCTS: Dict[str, Product] = {}
INVENTORY: Dict[str, InventoryItem] = {}
ORDERS: Dict[str, Order] = {}

# Pydantic I/O models
class ProductIn(BaseModel):
    sku: str
    name: str
    price: float
    specs: Optional[Dict[str, str]] = None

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
    items: List[OrderItemIn]
    shipping_address: Optional[Address] = None

class AvailabilityView(BaseModel):
    sku: str
    available: int
    reserved: int
    updated_at: datetime

class OrderSummaryView(BaseModel):
    id: str
    status: str
    items: List[OrderItemIn]
    total_qty: int

# FastAPI
app = FastAPI(title="01 Domain Model")

@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn):
    step("API POST /products -> create Product and ensure Inventory")
    pr = PRODUCTS.get(p.sku)
    if pr is None:
        pr = Product(sku=p.sku, name=p.name, price=p.price, specs=p.specs or {})
        PRODUCTS[p.sku] = pr
    else:
        pr.name, pr.price, pr.specs = p.name, p.price, p.specs or {}
    if p.sku not in INVENTORY:
        INVENTORY[p.sku] = InventoryItem(sku=p.sku)
    return p

@app.get("/products", response_model=List[ProductOut])
def list_products():
    step("API GET /products")
    return [ProductOut(sku=p.sku, name=p.name, price=p.price, specs=p.specs) for p in PRODUCTS.values()]

@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn):
    step("API POST /stock/receive")
    if s.sku not in PRODUCTS:
        raise HTTPException(404, "unknown SKU")
    inv = INVENTORY.setdefault(s.sku, InventoryItem(sku=s.sku))
    inv.increase(s.qty)
    return AvailabilityView(sku=s.sku, available=inv.available, reserved=inv.reserved, updated_at=datetime.now(timezone.utc))

@app.get("/availability/{sku}", response_model=AvailabilityView)
def get_availability(sku: str):
    step("API GET /availability/{sku}")
    inv = INVENTORY.get(sku)
    if not inv:
        raise HTTPException(404, "not found")
    return AvailabilityView(sku=sku, available=inv.available, reserved=inv.reserved, updated_at=datetime.now(timezone.utc))

@app.post("/orders", response_model=OrderSummaryView, status_code=201)
def place_order(o: OrderIn):
    step("API POST /orders -> validate stock, reserve, create order")
    for it in o.items:
        if it.sku not in INVENTORY:
            raise HTTPException(404, f"unknown SKU {it.sku}")
        if INVENTORY[it.sku].available < it.qty:
            raise HTTPException(409, f"insufficient stock for {it.sku}")
    for it in o.items:
        INVENTORY[it.sku].reserve(it.qty)
    order = Order(id=str(uuid4()), customer_id=o.customer_id, items=[OrderItem(**i.model_dump()) for i in o.items])
    ORDERS[order.id] = order
    return OrderSummaryView(id=order.id, status=order.status, items=o.items, total_qty=order.total_qty())

@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str):
    step("API POST /orders/{id}/pay -> mark paid and commit reservations")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    order.mark_paid()
    for it in order.items:
        INVENTORY[it.sku].commit(it.qty)
    return OrderSummaryView(id=order.id, status=order.status, items=[OrderItemIn(sku=i.sku, qty=i.qty) for i in order.items], total_qty=order.total_qty())

@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str):
    step("API POST /orders/{id}/cancel -> cancel and release reservations")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    order.cancel()
    for it in order.items:
        INVENTORY[it.sku].release(it.qty)
    return OrderSummaryView(id=order.id, status=order.status, items=[OrderItemIn(sku=i.sku, qty=i.qty) for i in order.items], total_qty=order.total_qty())

@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str):
    step("API GET /orders/{id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(id=order.id, status=order.status, items=[OrderItemIn(sku=i.sku, qty=i.qty) for i in order.items], total_qty=order.total_qty())

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8001)
