"""Domain-model FastAPI demo with in-memory state.

Run `python 01_domain_model.py` to start on port 8001.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException

from domain import InventoryItem, Order, OrderItem, Product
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

app = FastAPI(title="01 Domain Model")


@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn) -> ProductOut:
    """Create or update a product and ensure inventory exists."""
    print("[DomainAPI.create_product] ensuring product and inventory availability")
    product = PRODUCTS.get(p.sku)
    if product is None:
        product = Product(sku=p.sku, name=p.name, price=p.price, specs=p.specs or {})
        PRODUCTS[p.sku] = product
        print(f"[DomainAPI.create_product] created sku={p.sku}")
    else:
        product.name = p.name
        product.price = p.price
        product.specs = p.specs or {}
        print(f"[DomainAPI.create_product] updated sku={p.sku}")
    if p.sku not in INVENTORY:
        INVENTORY[p.sku] = InventoryItem(sku=p.sku)
        print(f"[DomainAPI.create_product] initialized inventory sku={p.sku}")
    return p


@app.get("/products", response_model=list[ProductOut])
def list_products() -> list[ProductOut]:
    """Return every known product."""
    print("[DomainAPI.list_products] listing products")
    return [
        ProductOut(
            sku=product.sku, name=product.name, price=product.price, specs=product.specs
        )
        for product in PRODUCTS.values()
    ]


@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn) -> AvailabilityView:
    """Increase inventory for the supplied SKU."""
    print(f"[DomainAPI.receive_stock] receiving sku={s.sku} qty={s.qty}")
    if s.sku not in PRODUCTS:
        raise HTTPException(404, "unknown SKU")
    inventory_item = INVENTORY.setdefault(s.sku, InventoryItem(sku=s.sku))
    inventory_item.increase(s.qty)
    return AvailabilityView(
        sku=s.sku,
        available=inventory_item.available,
        reserved=inventory_item.reserved,
        updated_at=datetime.now(UTC),
    )


@app.get("/availability/{sku}", response_model=AvailabilityView)
def get_availability(sku: str) -> AvailabilityView:
    """Return the availability view for a SKU."""
    print(f"[DomainAPI.get_availability] sku={sku}")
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
    """Validate stock, reserve items, and record a new order."""
    print(f"[DomainAPI.place_order] customer_id={o.customer_id}")
    for item in o.items:
        print(f"[DomainAPI.place_order] validating sku={item.sku} qty={item.qty}")
        if item.sku not in INVENTORY:
            raise HTTPException(404, f"unknown SKU {item.sku}")
        if INVENTORY[item.sku].available < item.qty:
            raise HTTPException(409, f"insufficient stock for {item.sku}")
    for item in o.items:
        INVENTORY[item.sku].reserve(item.qty)
    order = Order(
        id=str(uuid4()),
        customer_id=o.customer_id,
        items=[OrderItem(**item.model_dump()) for item in o.items],
    )
    ORDERS[order.id] = order
    print(f"[DomainAPI.place_order] order_id={order.id}")
    return OrderSummaryView(
        id=order.id,
        status=order.status,
        items=o.items,
        total_qty=order.total_qty(),
    )


@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str) -> OrderSummaryView:
    """Mark an order as paid and commit reservations."""
    print(f"[DomainAPI.pay_order] order_id={order_id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    order.mark_paid()
    for item in order.items:
        INVENTORY[item.sku].commit(item.qty)
    return OrderSummaryView(
        id=order.id,
        status=order.status,
        items=[OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        total_qty=order.total_qty(),
    )


@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str) -> OrderSummaryView:
    """Cancel an order and release reserved inventory."""
    print(f"[DomainAPI.cancel_order] order_id={order_id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    order.cancel()
    for item in order.items:
        INVENTORY[item.sku].release(item.qty)
    return OrderSummaryView(
        id=order.id,
        status=order.status,
        items=[OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        total_qty=order.total_qty(),
    )


@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str) -> OrderSummaryView:
    """Return a summary for the stored order."""
    print(f"[DomainAPI.get_order] order_id={order_id}")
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
    uvicorn.run(app, host="127.0.0.1", port=8001)
