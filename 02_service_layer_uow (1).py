
"""
02_service_layer_uow.py
-----------------------
Domain + Repository Pattern + Application Services + Unit of Work.
Start: `python 02_service_layer_uow.py` (Port 8002)
DEMO_DELAY env var controls step delay in seconds.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Iterable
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

# Domain
@dataclass
class OrderItem:
    sku: str
    qty: int

@dataclass
class Order:
    id: str
    customer_id: str
    items: List[OrderItem]
    status: str = "NEW"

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

# Repositories
class ProductRepository:
    def __init__(self, data: Dict[str, Product]):
        self.data = data

    def add(self, p: Product):
        step(f"Repo.products.add {p.sku}")
        self.data[p.sku] = p

    def get(self, sku: str) -> Optional[Product]:
        step(f"Repo.products.get {sku}")
        return self.data.get(sku)

    def list(self) -> Iterable[Product]:
        step("Repo.products.list")
        return list(self.data.values())

class InventoryRepository:
    def __init__(self, data: Dict[str, InventoryItem]):
        self.data = data

    def get(self, sku: str) -> Optional[InventoryItem]:
        step(f"Repo.inventory.get {sku}")
        return self.data.get(sku)

    def add(self, i: InventoryItem):
        step(f"Repo.inventory.add {i.sku}")
        self.data[i.sku] = i

class OrderRepository:
    def __init__(self, data: Dict[str, Order]):
        self.data = data

    def add(self, o: Order):
        step(f"Repo.orders.add {o.id}")
        self.data[o.id] = o

    def get(self, id_: str) -> Optional[Order]:
        step(f"Repo.orders.get {id_}")
        return self.data.get(id_)

# Unit of Work
class UnitOfWork:
    def __init__(self, products, inventory, orders):
        self.products = ProductRepository(products)
        self.inventory = InventoryRepository(inventory)
        self.orders = OrderRepository(orders)
        self._events: List[object] = []
        self._committed = False

    def collect_events(self) -> List[object]:
        ev, self._events = self._events, []
        return ev

    def add_event(self, event: object):
        step(f"UoW.add_event {type(event).__name__}")
        self._events.append(event)

    def commit(self):
        step("UoW.commit")
        self._committed = True

    def rollback(self):
        step("UoW.rollback")
        self._events.clear()
        self._committed = False

# Domain events
@dataclass
class StockReserved:
    order_id: str

@dataclass
class OutOfStock:
    order_id: str
    sku: str
    missing: int

@dataclass
class InventoryIncreased:
    sku: str
    qty: int

@dataclass
class OrderPaid:
    order_id: str

@dataclass
class OrderCancelled:
    order_id: str

# Services
def svc_create_product(uow: UnitOfWork, sku: str, name: str, price: float, specs: Optional[Dict[str, str]]):
    step("Service.create_product")
    p = uow.products.get(sku) or Product(sku=sku, name=name, price=price, specs=specs or {})
    p.name, p.price, p.specs = name, price, specs or {}
    uow.products.add(p)
    if not uow.inventory.get(sku):
        uow.inventory.add(InventoryItem(sku=sku))
    uow.commit()

def svc_receive_stock(uow: UnitOfWork, sku: str, qty: int):
    step("Service.receive_stock")
    if not uow.products.get(sku):
        raise KeyError("unknown SKU")
    inv = uow.inventory.get(sku) or InventoryItem(sku=sku)
    inv.increase(qty)
    uow.inventory.add(inv)
    uow.add_event(InventoryIncreased(sku=sku, qty=qty))
    uow.commit()

def svc_place_order(uow: UnitOfWork, customer_id: str, items: List[OrderItem]) -> Order:
    step("Service.place_order validate")
    for it in items:
        inv = uow.inventory.get(it.sku)
        if not inv:
            raise KeyError(f"unknown SKU {it.sku}")
        if inv.available < it.qty:
            uow.add_event(OutOfStock(order_id="pending", sku=it.sku, missing=it.qty - inv.available))
            raise ValueError(f"insufficient stock for {it.sku}")

    step("Service.place_order reserve")
    for it in items:
        uow.inventory.get(it.sku).reserve(it.qty)

    step("Service.place_order create order")
    order = Order(id=str(uuid4()), customer_id=customer_id, items=items)
    uow.orders.add(order)
    uow.add_event(StockReserved(order_id=order.id))
    uow.commit()
    return order

def svc_pay_order(uow: UnitOfWork, order_id: str):
    step("Service.pay_order")
    order = uow.orders.get(order_id)
    if not order:
        raise KeyError("order not found")
    order.mark_paid()
    for it in order.items:
        uow.inventory.get(it.sku).commit(it.qty)
    uow.add_event(OrderPaid(order_id=order.id))
    uow.commit()

def svc_cancel_order(uow: UnitOfWork, order_id: str):
    step("Service.cancel_order")
    order = uow.orders.get(order_id)
    if not order:
        raise KeyError("order not found")
    order.cancel()
    for it in order.items:
        uow.inventory.get(it.sku).release(it.qty)
    uow.add_event(OrderCancelled(order_id=order.id))
    uow.commit()

# In-memory stores
PRODUCTS: Dict[str, Product] = {}
INVENTORY: Dict[str, InventoryItem] = {}
ORDERS: Dict[str, Order] = {}

# Pydantic I/O
class ProductIn(BaseModel):
    sku: str
    name: str
    price: float
    specs: Optional[Dict[str, str]] = None

class ProductOut(ProductIn): ...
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
app = FastAPI(title="02 Service Layer + UoW")

def uow_factory() -> UnitOfWork:
    step("Create UoW")
    return UnitOfWork(PRODUCTS, INVENTORY, ORDERS)

@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn):
    step("API POST /products")
    uow = uow_factory()
    svc_create_product(uow, p.sku, p.name, p.price, p.specs or {})
    return p

@app.get("/products", response_model=List[ProductOut])
def list_products():
    step("API GET /products")
    return [ProductOut(sku=p.sku, name=p.name, price=p.price, specs=p.specs) for p in PRODUCTS.values()]

@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn):
    step("API POST /stock/receive")
    uow = uow_factory()
    try:
        svc_receive_stock(uow, s.sku, s.qty)
    except KeyError:
        raise HTTPException(404, "unknown SKU")
    inv = INVENTORY[s.sku]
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
    step("API POST /orders")
    uow = uow_factory()
    try:
        order = svc_place_order(uow, o.customer_id, [OrderItem(**i.model_dump()) for i in o.items])
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return OrderSummaryView(id=order.id, status=order.status, items=o.items, total_qty=order.total_qty())

@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str):
    step("API POST /orders/{id}/pay")
    uow = uow_factory()
    try:
        svc_pay_order(uow, order_id)
    except KeyError:
        raise HTTPException(404, "order not found")
    order = ORDERS[order_id]
    return OrderSummaryView(id=order.id, status=order.status, items=[OrderItemIn(sku=i.sku, qty=i.qty) for i in order.items], total_qty=order.total_qty())

@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str):
    step("API POST /orders/{id}/cancel")
    uow = uow_factory()
    try:
        svc_cancel_order(uow, order_id)
    except KeyError:
        raise HTTPException(404, "order not found")
    order = ORDERS[order_id]
    return OrderSummaryView(id=order.id, status=order.status, items=[OrderItemIn(sku=i.sku, qty=i.qty) for i in order.items], total_qty=order.total_qty())

@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str):
    step("API GET /orders/{id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(id=order.id, status=order.status, items=[OrderItemIn(sku=i.sku, qty=i.qty) for i in order.items], total_qty=order.total_qty())

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8002)
