"""Service-layer FastAPI demo with an in-memory unit of work.

Run `python 02_service_layer_uow.py` to start on port 8002.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException

from domain import InventoryItem, Order, OrderItem, Product
from messages import (
    InventoryIncreased,
    OrderCancelled,
    OrderPaid,
    OutOfStock,
    StockReserved,
)
from persistence import UnitOfWork
from schemas import (
    AvailabilityView,
    OrderIn,
    OrderItemIn,
    OrderSummaryView,
    ProductIn,
    ProductOut,
    StockIn,
)

PRODUCTS: dict[str, Product] = {}
INVENTORY: dict[str, InventoryItem] = {}
ORDERS: dict[str, Order] = {}

app = FastAPI(title="02 Service Layer + UoW")


def svc_create_product(
    uow: UnitOfWork, sku: str, name: str, price: float, specs: dict[str, str]
) -> None:
    """Create or update a product through the unit of work."""
    print(f"[Service.svc_create_product] sku={sku}")
    product = uow.products.get(sku) or Product(
        sku=sku, name=name, price=price, specs=specs or {}
    )
    product.name, product.price, product.specs = name, price, specs or {}
    uow.products.add(product)
    if not uow.inventory.get(sku):
        uow.inventory.add(InventoryItem(sku=sku))
        print(f"[Service.svc_create_product] initialized inventory sku={sku}")
    uow.commit()


def svc_receive_stock(uow: UnitOfWork, sku: str, qty: int) -> None:
    """Receive stock and emit an inventory increased event."""
    print(f"[Service.svc_receive_stock] sku={sku} qty={qty}")
    if not uow.products.get(sku):
        raise KeyError("unknown SKU")
    inventory_item = uow.inventory.get(sku) or InventoryItem(sku=sku)
    inventory_item.increase(qty)
    uow.inventory.add(inventory_item)
    uow.add_event(InventoryIncreased(sku=sku, qty=qty))
    uow.commit()


def svc_place_order(uow: UnitOfWork, customer_id: str, items: list[OrderItem]) -> Order:
    """Validate availability, reserve stock, and create an order."""
    print(f"[Service.svc_place_order] customer_id={customer_id}")
    for item in items:
        print(f"[Service.svc_place_order] validating sku={item.sku} qty={item.qty}")
        inventory_item = uow.inventory.get(item.sku)
        if not inventory_item:
            raise KeyError(f"unknown SKU {item.sku}")
        if inventory_item.available < item.qty:
            missing = item.qty - inventory_item.available
            uow.add_event(OutOfStock(order_id="pending", sku=item.sku, missing=missing))
            raise ValueError(f"insufficient stock for {item.sku}")
    for item in items:
        uow.inventory.get(item.sku).reserve(item.qty)
        print(f"[Service.svc_place_order] reserved sku={item.sku} qty={item.qty}")
    order = Order(id=str(uuid4()), customer_id=customer_id, items=items)
    uow.orders.add(order)
    uow.add_event(StockReserved(order_id=order.id))
    uow.commit()
    print(f"[Service.svc_place_order] order_id={order.id}")
    return order


def svc_pay_order(uow: UnitOfWork, order_id: str) -> None:
    """Mark an order as paid and commit reservations."""
    print(f"[Service.svc_pay_order] order_id={order_id}")
    order = uow.orders.get(order_id)
    if not order:
        raise KeyError("order not found")
    order.mark_paid()
    for item in order.items:
        uow.inventory.get(item.sku).commit(item.qty)
    uow.add_event(OrderPaid(order_id=order.id))
    uow.commit()


def svc_cancel_order(uow: UnitOfWork, order_id: str) -> None:
    """Cancel an order and release reserved inventory."""
    print(f"[Service.svc_cancel_order] order_id={order_id}")
    order = uow.orders.get(order_id)
    if not order:
        raise KeyError("order not found")
    order.cancel()
    for item in order.items:
        uow.inventory.get(item.sku).release(item.qty)
    uow.add_event(OrderCancelled(order_id=order.id))
    uow.commit()


def uow_factory() -> UnitOfWork:
    """Instantiate a unit of work backed by module-level stores."""
    print("[Service.uow_factory] creating unit of work")
    return UnitOfWork(PRODUCTS, INVENTORY, ORDERS)


@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn) -> ProductOut:
    """API endpoint: create or update a product."""
    print("[API.create_product] request received")
    uow = uow_factory()
    svc_create_product(uow, p.sku, p.name, p.price, p.specs or {})
    return p


@app.get("/products", response_model=list[ProductOut])
def list_products() -> list[ProductOut]:
    """API endpoint: list available products."""
    print("[API.list_products] request received")
    return [
        ProductOut(
            sku=product.sku, name=product.name, price=product.price, specs=product.specs
        )
        for product in PRODUCTS.values()
    ]


@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn) -> AvailabilityView:
    """API endpoint: receive inventory for a SKU."""
    print(f"[API.receive_stock] sku={s.sku} qty={s.qty}")
    uow = uow_factory()
    try:
        svc_receive_stock(uow, s.sku, s.qty)
    except KeyError as exc:
        raise HTTPException(404, "unknown SKU") from exc
    inventory_item = INVENTORY[s.sku]
    return AvailabilityView(
        sku=s.sku,
        available=inventory_item.available,
        reserved=inventory_item.reserved,
        updated_at=datetime.now(UTC),
    )


@app.get("/availability/{sku}", response_model=AvailabilityView)
def get_availability(sku: str) -> AvailabilityView:
    """API endpoint: return availability metrics for a SKU."""
    print(f"[API.get_availability] sku={sku}")
    inventory_item = INVENTORY.get(sku)
    if not inventory_item:
        raise HTTPException(404, "not found")
    return AvailabilityView(
        sku=sku,
        available=inventory_item.available,
        reserved=inventory_item.reserved,
        updated_at=datetime.now(UTC),
    )


@app.post("/orders", response_model=OrderSummaryView, status_code=201)
def place_order(o: OrderIn) -> OrderSummaryView:
    """API endpoint: place an order and reserve stock."""
    print(f"[API.place_order] customer_id={o.customer_id}")
    uow = uow_factory()
    try:
        order = svc_place_order(
            uow, o.customer_id, [OrderItem(**item.model_dump()) for item in o.items]
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return OrderSummaryView(
        id=order.id, status=order.status, items=o.items, total_qty=order.total_qty()
    )


@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str) -> OrderSummaryView:
    """API endpoint: mark an order as paid."""
    print(f"[API.pay_order] order_id={order_id}")
    uow = uow_factory()
    try:
        svc_pay_order(uow, order_id)
    except KeyError as exc:
        raise HTTPException(404, "order not found") from exc
    order = ORDERS[order_id]
    return OrderSummaryView(
        id=order.id,
        status=order.status,
        items=[OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        total_qty=order.total_qty(),
    )


@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str) -> OrderSummaryView:
    """API endpoint: cancel an order and release inventory."""
    print(f"[API.cancel_order] order_id={order_id}")
    uow = uow_factory()
    try:
        svc_cancel_order(uow, order_id)
    except KeyError as exc:
        raise HTTPException(404, "order not found") from exc
    order = ORDERS[order_id]
    return OrderSummaryView(
        id=order.id,
        status=order.status,
        items=[OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        total_qty=order.total_qty(),
    )


@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str) -> OrderSummaryView:
    """API endpoint: return the stored order summary."""
    print(f"[API.get_order] order_id={order_id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(
        id=order.id,
        status=order.status,
        items=[OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        total_qty=order.total_qty(),
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8002)
