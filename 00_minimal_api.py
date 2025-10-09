"""Naive FastAPI API without a domain model.

Run `python 00_minimal_api.py` to start on port 8000.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException

from schemas import (
    AvailabilityView,
    OrderIn,
    OrderItemIn,
    OrderSummaryView,
    ProductIn,
    ProductOut,
    StockIn,
)

PRODUCTS: dict[str, dict[str, Any]] = {}
INVENTORY: dict[str, dict[str, int]] = {}
ORDERS: dict[str, dict[str, Any]] = {}

app = FastAPI(title="00 Naive API")


@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn) -> ProductOut:
    """Persist the product and ensure inventory exists."""
    print("[API.create_product] storing product and ensuring inventory")
    PRODUCTS[p.sku] = {
        "sku": p.sku,
        "name": p.name,
        "price": p.price,
        "specs": p.specs or {},
    }
    INVENTORY.setdefault(p.sku, {"available": 0, "reserved": 0})
    return p


@app.get("/products", response_model=list[ProductOut])
def list_products() -> list[ProductOut]:
    """Return every stored product."""
    print("[API.list_products] reading all products")
    return [ProductOut(**product) for product in PRODUCTS.values()]


@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn) -> AvailabilityView:
    """Increase available stock for a SKU."""
    print(f"[API.receive_stock] receiving sku={s.sku} qty={s.qty}")
    if s.sku not in PRODUCTS:
        raise HTTPException(404, "unknown SKU")
    inventory = INVENTORY.setdefault(s.sku, {"available": 0, "reserved": 0})
    inventory["available"] += s.qty
    return AvailabilityView(
        sku=s.sku,
        available=inventory["available"],
        reserved=inventory["reserved"],
        updated_at=datetime.now(UTC),
    )


@app.get("/availability/{sku}", response_model=AvailabilityView)
def get_availability(sku: str) -> AvailabilityView:
    """Return the availability view for the requested SKU."""
    print(f"[API.get_availability] sku={sku}")
    inventory = INVENTORY.get(sku)
    if not inventory:
        raise HTTPException(404, "not found")
    return AvailabilityView(
        sku=sku,
        available=inventory["available"],
        reserved=inventory["reserved"],
        updated_at=datetime.now(UTC),
    )


@app.post("/orders", response_model=OrderSummaryView, status_code=201)
def place_order(o: OrderIn) -> OrderSummaryView:
    """Reserve stock and persist a new order."""
    print(f"[API.place_order] customer_id={o.customer_id}")
    for item in o.items:
        print(f"[API.place_order] validating sku={item.sku} qty={item.qty}")
        inventory = INVENTORY.get(item.sku)
        if not inventory:
            raise HTTPException(404, f"unknown SKU {item.sku}")
        if inventory["available"] < item.qty:
            raise HTTPException(409, f"insufficient stock for {item.sku}")
    for item in o.items:
        inventory = INVENTORY[item.sku]
        inventory["available"] -= item.qty
        inventory["reserved"] += item.qty
        print(f"[API.place_order] reserved sku={item.sku} qty={item.qty}")
    order_id = str(uuid4())
    ORDERS[order_id] = {
        "id": order_id,
        "customer_id": o.customer_id,
        "status": "NEW",
        "items": [item.model_dump() for item in o.items],
    }
    total_qty = sum(item.qty for item in o.items)
    print(f"[API.place_order] order_id={order_id} total_qty={total_qty}")
    return OrderSummaryView(
        id=order_id,
        status="NEW",
        items=o.items,
        total_qty=total_qty,
    )


@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str) -> OrderSummaryView:
    """Commit reserved stock for the order."""
    print(f"[API.pay_order] order_id={order_id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    if order["status"] != "NEW":
        raise HTTPException(409, "only NEW -> PAID allowed")
    for item in order["items"]:
        inventory = INVENTORY[item["sku"]]
        if inventory["reserved"] < item["qty"]:
            raise HTTPException(409, "not enough reserved to commit")
        inventory["reserved"] -= item["qty"]
        print(f"[API.pay_order] committed sku={item['sku']} qty={item['qty']}")
    order["status"] = "PAID"
    return OrderSummaryView(
        id=order_id,
        status="PAID",
        items=[OrderItemIn(**item) for item in order["items"]],
        total_qty=sum(item["qty"] for item in order["items"]),
    )


@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str) -> OrderSummaryView:
    """Release reserved stock and cancel the order."""
    print(f"[API.cancel_order] order_id={order_id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    if order["status"] == "PAID":
        raise HTTPException(409, "paid order cannot be canceled")
    for item in order["items"]:
        inventory = INVENTORY[item["sku"]]
        if inventory["reserved"] < item["qty"]:
            raise HTTPException(409, "not enough reserved to release")
        inventory["reserved"] -= item["qty"]
        inventory["available"] += item["qty"]
        print(f"[API.cancel_order] released sku={item['sku']} qty={item['qty']}")
    order["status"] = "CANCELLED"
    return OrderSummaryView(
        id=order_id,
        status="CANCELLED",
        items=[OrderItemIn(**item) for item in order["items"]],
        total_qty=sum(item["qty"] for item in order["items"]),
    )


@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str) -> OrderSummaryView:
    """Return a summary of the stored order."""
    print(f"[API.get_order] order_id={order_id}")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(
        id=order_id,
        status=order["status"],
        items=[OrderItemIn(**item) for item in order["items"]],
        total_qty=sum(item["qty"] for item in order["items"]),
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
