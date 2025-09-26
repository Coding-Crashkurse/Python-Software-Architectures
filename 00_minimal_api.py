
"""
00_minimal_api.py
-----------------
Intentionally naive implementation without a domain model or services.
All logic is hard-wired inside the HTTP layer. Single file for demo.
Start: `python 00_minimal_api.py` (Port 8000)
Set DEMO_DELAY seconds via environment variable to slow down steps.
"""

from typing import Dict, List, Optional, Any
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

# Hard-wired state (bad on purpose)
PRODUCTS: Dict[str, Dict[str, Any]] = {}
INVENTORY: Dict[str, Dict[str, int]] = {}
ORDERS: Dict[str, Dict[str, Any]] = {}

# Pydantic I/O models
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

app = FastAPI(title="00 Naive API")

@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn):
    step("HTTP /products - store product and init inventory (naive)")
    PRODUCTS[p.sku] = {"sku": p.sku, "name": p.name, "price": p.price, "specs": p.specs or {}}
    INVENTORY.setdefault(p.sku, {"available": 0, "reserved": 0})
    return p

@app.get("/products", response_model=List[ProductOut])
def list_products():
    step("HTTP GET /products - naive read")
    return [ProductOut(**v) for v in PRODUCTS.values()]

@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn):
    step("HTTP POST /stock/receive - naive increase available")
    if s.sku not in PRODUCTS:
        raise HTTPException(404, "unknown SKU")
    inv = INVENTORY.setdefault(s.sku, {"available": 0, "reserved": 0})
    inv["available"] += s.qty
    return AvailabilityView(sku=s.sku, available=inv["available"], reserved=inv["reserved"], updated_at=datetime.now(timezone.utc))

@app.get("/availability/{sku}", response_model=AvailabilityView)
def get_availability(sku: str):
    step("HTTP GET /availability/{sku} - naive read")
    inv = INVENTORY.get(sku)
    if not inv:
        raise HTTPException(404, "not found")
    return AvailabilityView(sku=sku, available=inv["available"], reserved=inv["reserved"], updated_at=datetime.now(timezone.utc))

@app.post("/orders", response_model=OrderSummaryView, status_code=201)
def place_order(o: OrderIn):
    step("HTTP POST /orders - naive reserve and create order")
    for item in o.items:
        inv = INVENTORY.get(item.sku)
        if not inv:
            raise HTTPException(404, f"unknown SKU {item.sku}")
        if inv["available"] < item.qty:
            raise HTTPException(409, f"insufficient stock for {item.sku}")
    for item in o.items:
        inv = INVENTORY[item.sku]
        inv["available"] -= item.qty
        inv["reserved"] += item.qty
    order_id = str(uuid4())
    ORDERS[order_id] = {
        "id": order_id,
        "customer_id": o.customer_id,
        "status": "NEW",
        "items": [item.model_dump() for item in o.items],
    }
    total_qty = sum(i.qty for i in o.items)
    return OrderSummaryView(id=order_id, status="NEW", items=o.items, total_qty=total_qty)

@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str):
    step("HTTP POST /orders/{id}/pay - naive commit reservations")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    if order["status"] != "NEW":
        raise HTTPException(409, "only NEW -> PAID allowed")
    for it in order["items"]:
        inv = INVENTORY[it["sku"]]
        if inv["reserved"] < it["qty"]:
            raise HTTPException(409, "not enough reserved to commit")
        inv["reserved"] -= it["qty"]
    order["status"] = "PAID"
    return OrderSummaryView(id=order_id, status="PAID", items=[OrderItemIn(**i) for i in order["items"]], total_qty=sum(i["qty"] for i in order["items"]))

@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str):
    step("HTTP POST /orders/{id}/cancel - naive release reservations")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    if order["status"] == "PAID":
        raise HTTPException(409, "paid order cannot be canceled")
    for it in order["items"]:
        inv = INVENTORY[it["sku"]]
        if inv["reserved"] < it["qty"]:
            raise HTTPException(409, "not enough reserved to release")
        inv["reserved"] -= it["qty"]
        inv["available"] += it["qty"]
    order["status"] = "CANCELLED"
    return OrderSummaryView(id=order_id, status="CANCELLED", items=[OrderItemIn(**i) for i in order["items"]], total_qty=sum(i["qty"] for i in order["items"]))

@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str):
    step("HTTP GET /orders/{id} - naive read")
    order = ORDERS.get(order_id)
    if not order:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(id=order_id, status=order["status"], items=[OrderItemIn(**i) for i in order["items"]], total_qty=sum(i["qty"] for i in order["items"]))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
