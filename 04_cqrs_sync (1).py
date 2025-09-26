
"""
04_cqrs_sync.py
---------------
Synchronous CQRS: write side like 03, reads come from projections.
Start: `python 04_cqrs_sync.py` (Port 8004)
DEMO_DELAY env var controls step delay in seconds.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Callable, Type, Iterable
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

# Repositories + UoW
class ProductRepository:
    def __init__(self, data: Dict[str, Product]): self.data = data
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
    def __init__(self, data: Dict[str, InventoryItem]): self.data = data
    def get(self, sku: str) -> Optional[InventoryItem]:
        step(f"Repo.inventory.get {sku}")
        return self.data.get(sku)
    def add(self, i: InventoryItem):
        step(f"Repo.inventory.add {i.sku}")
        self.data[i.sku] = i

class OrderRepository:
    def __init__(self, data: Dict[str, Order]): self.data = data
    def add(self, o: Order):
        step(f"Repo.orders.add {o.id}")
        self.data[o.id] = o
    def get(self, id_: str) -> Optional[Order]:
        step(f"Repo.orders.get {id_}")
        return self.data.get(id_)

class UnitOfWork:
    def __init__(self, products, inventory, orders):
        self.products = ProductRepository(products)
        self.inventory = InventoryRepository(inventory)
        self.orders = OrderRepository(orders)
        self.events: List[object] = []
        self._committed = False

    def add_event(self, e: object):
        step(f"UoW.add_event {type(e).__name__}")
        self.events.append(e)
    def collect_events(self) -> List[object]:
        ev, self.events = self.events, []
        return ev
    def commit(self):
        step("UoW.commit")
        self._committed = True
    def rollback(self):
        step("UoW.rollback")
        self.events.clear(); self._committed = False

# Commands
@dataclass
class CreateProduct:
    sku: str; name: str; price: float; specs: Dict[str, str]

@dataclass
class ReceiveStock:
    sku: str; qty: int

@dataclass
class PlaceOrder:
    customer_id: str; items: List[OrderItem]

@dataclass
class PayOrder:
    order_id: str

@dataclass
class CancelOrder:
    order_id: str

# Events
@dataclass
class StockReserved:
    order_id: str

@dataclass
class OutOfStock:
    order_id: str; sku: str; missing: int

@dataclass
class InventoryIncreased:
    sku: str; qty: int

@dataclass
class OrderPaid:
    order_id: str

@dataclass
class OrderCancelled:
    order_id: str

# Command Handlers
def handle_create_product(uow: UnitOfWork, cmd: CreateProduct):
    step("Handler.CreateProduct")
    p = uow.products.get(cmd.sku) or Product(sku=cmd.sku, name=cmd.name, price=cmd.price, specs=cmd.specs or {})
    p.name, p.price, p.specs = cmd.name, cmd.price, cmd.specs or {}
    uow.products.add(p)
    if not uow.inventory.get(cmd.sku):
        uow.inventory.add(InventoryItem(sku=cmd.sku))
    uow.commit()

def handle_receive_stock(uow: UnitOfWork, cmd: ReceiveStock):
    step("Handler.ReceiveStock")
    if not uow.products.get(cmd.sku):
        raise KeyError("unknown SKU")
    inv = uow.inventory.get(cmd.sku) or InventoryItem(sku=cmd.sku)
    inv.increase(cmd.qty)
    uow.inventory.add(inv)
    uow.add_event(InventoryIncreased(sku=cmd.sku, qty=cmd.qty))
    uow.commit()

def handle_place_order(uow: UnitOfWork, cmd: PlaceOrder) -> Order:
    step("Handler.PlaceOrder validate")
    for it in cmd.items:
        inv = uow.inventory.get(it.sku)
        if not inv:
            raise KeyError(f"unknown SKU {it.sku}")
        if inv.available < it.qty:
            uow.add_event(OutOfStock(order_id="pending", sku=it.sku, missing=it.qty - inv.available))
            raise ValueError(f"insufficient stock for {it.sku}")

    step("Handler.PlaceOrder reserve")
    for it in cmd.items:
        uow.inventory.get(it.sku).reserve(it.qty)

    step("Handler.PlaceOrder create order")
    order = Order(id=str(uuid4()), customer_id=cmd.customer_id, items=cmd.items)
    uow.orders.add(order)
    uow.add_event(StockReserved(order_id=order.id))
    uow.commit()
    return order

def handle_pay_order(uow: UnitOfWork, cmd: PayOrder):
    step("Handler.PayOrder")
    order = uow.orders.get(cmd.order_id)
    if not order:
        raise KeyError("order not found")
    order.mark_paid()
    for it in order.items:
        uow.inventory.get(it.sku).commit(it.qty)
    uow.add_event(OrderPaid(order_id=order.id))
    uow.commit()

def handle_cancel_order(uow: UnitOfWork, cmd: CancelOrder):
    step("Handler.CancelOrder")
    order = uow.orders.get(cmd.order_id)
    if not order:
        raise KeyError("order not found")
    order.cancel()
    for it in order.items:
        uow.inventory.get(it.sku).release(it.qty)
    uow.add_event(OrderCancelled(order_id=order.id))
    uow.commit()

# Projections
PRODUCT_VIEW: Dict[str, Dict] = {}
AVAILABILITY_VIEW: Dict[str, Dict] = {}
ORDER_VIEW: Dict[str, Dict] = {}

def now():
    return datetime.now(timezone.utc)

# Event Handlers -> Projections
def on_out_of_stock(uow: UnitOfWork, evt: OutOfStock):
    print(f"[EVENT] OutOfStock sku={evt.sku} missing={evt.missing}")

def on_stock_reserved(uow: UnitOfWork, evt: StockReserved):
    step("Projection.on_stock_reserved -> update ORDER_VIEW and AVAILABILITY_VIEW")
    order = uow.orders.get(evt.order_id)
    if not order:
        return
    ORDER_VIEW[order.id] = {
        "id": order.id,
        "status": order.status,
        "items": [{"sku": i.sku, "qty": i.qty} for i in order.items],
        "total_qty": order.total_qty(),
        "updated_at": now(),
    }
    for it in order.items:
        inv = uow.inventory.get(it.sku)
        AVAILABILITY_VIEW[it.sku] = {
            "sku": it.sku,
            "available": inv.available,
            "reserved": inv.reserved,
            "updated_at": now(),
        }

def on_inventory_increased(uow: UnitOfWork, evt: InventoryIncreased):
    step("Projection.on_inventory_increased -> update AVAILABILITY_VIEW")
    inv = uow.inventory.get(evt.sku)
    AVAILABILITY_VIEW[evt.sku] = {
        "sku": evt.sku,
        "available": inv.available,
        "reserved": inv.reserved,
        "updated_at": now(),
    }

def on_order_paid(uow: UnitOfWork, evt: OrderPaid):
    step("Projection.on_order_paid -> update ORDER_VIEW and AVAILABILITY_VIEW")
    order = uow.orders.get(evt.order_id)
    if not order: return
    ORDER_VIEW[order.id]["status"] = order.status
    ORDER_VIEW[order.id]["updated_at"] = now()
    for it in order.items:
        inv = uow.inventory.get(it.sku)
        AVAILABILITY_VIEW[it.sku] = {
            "sku": it.sku,
            "available": inv.available,
            "reserved": inv.reserved,
            "updated_at": now(),
        }

def on_order_cancelled(uow: UnitOfWork, evt: OrderCancelled):
    step("Projection.on_order_cancelled -> update ORDER_VIEW and AVAILABILITY_VIEW")
    order = uow.orders.get(evt.order_id)
    if not order: return
    ORDER_VIEW[order.id]["status"] = order.status
    ORDER_VIEW[order.id]["updated_at"] = now()
    for it in order.items:
        inv = uow.inventory.get(it.sku)
        AVAILABILITY_VIEW[it.sku] = {
            "sku": it.sku,
            "available": inv.available,
            "reserved": inv.reserved,
            "updated_at": now(),
        }

# MessageBus
class MessageBus:
    def __init__(self, uow_factory, command_handlers: Dict[Type, Callable], event_handlers: Dict[Type, List]):
        self.uow_factory = uow_factory
        self.command_handlers = command_handlers
        self.event_handlers = event_handlers

    def handle(self, message):
        step(f"Bus.handle {type(message).__name__}")
        if type(message) in self.command_handlers:
            uow = self.uow_factory()
            result = self.command_handlers[type(message)](uow, message)
            for evt in uow.collect_events():
                self._publish(evt)
            return result
        raise KeyError(f"no handler for {type(message)}")

    def _publish(self, event):
        step(f"Bus.publish {type(event).__name__}")
        handlers = self.event_handlers.get(type(event), [])
        for h in handlers:
            uow = self.uow_factory()
            h(uow, event)

# Stores + Bus
PRODUCTS: Dict[str, Product] = {}
INVENTORY: Dict[str, InventoryItem] = {}
ORDERS: Dict[str, Order] = {}

def uow_factory() -> UnitOfWork:
    step("Create UoW")
    return UnitOfWork(PRODUCTS, INVENTORY, ORDERS)

bus = MessageBus(
    uow_factory=uow_factory,
    command_handlers={
        CreateProduct: handle_create_product,
        ReceiveStock: handle_receive_stock,
        PlaceOrder: handle_place_order,
        PayOrder: handle_pay_order,
        CancelOrder: handle_cancel_order,
    },
    event_handlers={
        OutOfStock: [on_out_of_stock],
        StockReserved: [on_stock_reserved],
        InventoryIncreased: [on_inventory_increased],
        OrderPaid: [on_order_paid],
        OrderCancelled: [on_order_cancelled],
    },
)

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

class ProductView(BaseModel):
    sku: str; name: str; price: float; specs: Dict[str, str]

class AvailabilityView(BaseModel):
    sku: str; available: int; reserved: int; updated_at: datetime

class OrderSummaryView(BaseModel):
    id: str; status: str; items: List[OrderItemIn]; total_qty: int

# FastAPI
app = FastAPI(title="04 CQRS Sync")

@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn):
    step("API POST /products")
    bus.handle(CreateProduct(sku=p.sku, name=p.name, price=p.price, specs=p.specs or {}))
    PRODUCT_VIEW[p.sku] = {"sku": p.sku, "name": p.name, "price": p.price, "specs": p.specs or {}}
    return p

@app.get("/products", response_model=List[ProductView])
def list_products():
    step("API GET /products (read model)")
    return [ProductView(**v) for v in PRODUCT_VIEW.values()]

@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn):
    step("API POST /stock/receive")
    try:
        bus.handle(ReceiveStock(sku=s.sku, qty=s.qty))
    except KeyError:
        raise HTTPException(404, "unknown SKU")
    return AvailabilityView(**AVAILABILITY_VIEW[s.sku])

@app.get("/availability/{sku}", response_model=AvailabilityView)
def get_availability(sku: str):
    step("API GET /availability/{sku} (read model)")
    v = AVAILABILITY_VIEW.get(sku)
    if not v:
        raise HTTPException(404, "not found")
    return AvailabilityView(**v)

@app.post("/orders", response_model=OrderSummaryView, status_code=201)
def place_order(o: OrderIn):
    step("API POST /orders")
    try:
        order = bus.handle(PlaceOrder(customer_id=o.customer_id, items=[OrderItem(**i.model_dump()) for i in o.items]))
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return OrderSummaryView(**ORDER_VIEW[order.id])

@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str):
    step("API POST /orders/{id}/pay")
    try:
        bus.handle(PayOrder(order_id=order_id))
    except KeyError:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(**ORDER_VIEW[order_id])

@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str):
    step("API POST /orders/{id}/cancel")
    try:
        bus.handle(CancelOrder(order_id=order_id))
    except KeyError:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(**ORDER_VIEW[order_id])

@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str):
    step("API GET /orders/{id} (read model)")
    v = ORDER_VIEW.get(order_id)
    if not v:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(**v)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8004)
