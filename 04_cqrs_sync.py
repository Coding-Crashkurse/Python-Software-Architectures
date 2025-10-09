"""Synchronous CQRS FastAPI demo with read projections.

Run `python 04_cqrs_sync.py` to start on port 8004.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException

from domain import InventoryItem, Order, OrderItem, Product
from messages import (
    CancelOrder,
    CreateProduct,
    InventoryIncreased,
    OrderCancelled,
    OrderPaid,
    OutOfStock,
    PayOrder,
    PlaceOrder,
    ReceiveStock,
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
    ProductView,
    StockIn,
)

PRODUCTS: dict[str, Product] = {}
INVENTORY: dict[str, InventoryItem] = {}
ORDERS: dict[str, Order] = {}
PRODUCT_VIEW: dict[str, dict[str, object]] = {}
AVAILABILITY_VIEW: dict[str, dict[str, object]] = {}
ORDER_VIEW: dict[str, dict[str, object]] = {}

app = FastAPI(title="04 CQRS Sync")


def now() -> datetime:
    """Return the current UTC timestamp for projections."""
    return datetime.now(UTC)


def handle_create_product(uow: UnitOfWork, cmd: CreateProduct) -> None:
    """Handle product creation and update the read model."""
    print(f"[Handler.handle_create_product] sku={cmd.sku}")
    product = uow.products.get(cmd.sku) or Product(
        sku=cmd.sku, name=cmd.name, price=cmd.price, specs=cmd.specs or {}
    )
    product.name, product.price, product.specs = cmd.name, cmd.price, cmd.specs or {}
    uow.products.add(product)
    if not uow.inventory.get(cmd.sku):
        uow.inventory.add(InventoryItem(sku=cmd.sku))
        print(f"[Handler.handle_create_product] initialized inventory sku={cmd.sku}")
    PRODUCT_VIEW[cmd.sku] = {
        "sku": cmd.sku,
        "name": cmd.name,
        "price": cmd.price,
        "specs": cmd.specs or {},
    }
    uow.commit()


def handle_receive_stock(uow: UnitOfWork, cmd: ReceiveStock) -> None:
    """Handle stock receptions and raise inventory events."""
    print(f"[Handler.handle_receive_stock] sku={cmd.sku} qty={cmd.qty}")
    if not uow.products.get(cmd.sku):
        raise KeyError("unknown SKU")
    inventory_item = uow.inventory.get(cmd.sku) or InventoryItem(sku=cmd.sku)
    inventory_item.increase(cmd.qty)
    uow.inventory.add(inventory_item)
    uow.add_event(InventoryIncreased(sku=cmd.sku, qty=cmd.qty))
    uow.commit()


def handle_place_order(uow: UnitOfWork, cmd: PlaceOrder) -> Order:
    """Validate inventory, reserve it, and create the order."""
    print(f"[Handler.handle_place_order] customer_id={cmd.customer_id}")
    for item in cmd.items:
        print(f"[Handler.handle_place_order] validating sku={item.sku} qty={item.qty}")
        inventory_item = uow.inventory.get(item.sku)
        if not inventory_item:
            raise KeyError(f"unknown SKU {item.sku}")
        if inventory_item.available < item.qty:
            missing = item.qty - inventory_item.available
            uow.add_event(OutOfStock(order_id="pending", sku=item.sku, missing=missing))
            raise ValueError(f"insufficient stock for {item.sku}")
    for item in cmd.items:
        uow.inventory.get(item.sku).reserve(item.qty)
        print(f"[Handler.handle_place_order] reserved sku={item.sku} qty={item.qty}")
    order = Order(id=str(uuid4()), customer_id=cmd.customer_id, items=cmd.items)
    uow.orders.add(order)
    uow.add_event(StockReserved(order_id=order.id))
    uow.commit()
    print(f"[Handler.handle_place_order] order_id={order.id}")
    return order


def handle_pay_order(uow: UnitOfWork, cmd: PayOrder) -> None:
    """Handle payment commands and commit reservations."""
    print(f"[Handler.handle_pay_order] order_id={cmd.order_id}")
    order = uow.orders.get(cmd.order_id)
    if not order:
        raise KeyError("order not found")
    order.mark_paid()
    for item in order.items:
        uow.inventory.get(item.sku).commit(item.qty)
    uow.add_event(OrderPaid(order_id=order.id))
    uow.commit()


def handle_cancel_order(uow: UnitOfWork, cmd: CancelOrder) -> None:
    """Handle cancellation commands and release reservations."""
    print(f"[Handler.handle_cancel_order] order_id={cmd.order_id}")
    order = uow.orders.get(cmd.order_id)
    if not order:
        raise KeyError("order not found")
    order.cancel()
    for item in order.items:
        uow.inventory.get(item.sku).release(item.qty)
    uow.add_event(OrderCancelled(order_id=order.id))
    uow.commit()


def on_out_of_stock(_: UnitOfWork, event: OutOfStock) -> None:
    """Log out-of-stock events raised by the domain."""
    message = (
        "[Event.on_out_of_stock] "
        f"order_id={event.order_id} sku={event.sku} missing={event.missing}"
    )
    print(message)


def on_stock_reserved(_: UnitOfWork, event: StockReserved) -> None:
    """Update read models when stock reservation succeeds."""
    print(f"[Event.on_stock_reserved] order_id={event.order_id}")
    order = ORDERS[event.order_id]
    ORDER_VIEW[event.order_id] = {
        "id": order.id,
        "status": order.status,
        "items": [OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        "total_qty": order.total_qty(),
    }
    for item in order.items:
        inventory_item = INVENTORY[item.sku]
        AVAILABILITY_VIEW[item.sku] = {
            "sku": item.sku,
            "available": inventory_item.available,
            "reserved": inventory_item.reserved,
            "updated_at": now(),
        }


def on_inventory_increased(_: UnitOfWork, event: InventoryIncreased) -> None:
    """Refresh availability projections after inventory changes."""
    print(f"[Event.on_inventory_increased] sku={event.sku}")
    inventory_item = INVENTORY[event.sku]
    AVAILABILITY_VIEW[event.sku] = {
        "sku": event.sku,
        "available": inventory_item.available,
        "reserved": inventory_item.reserved,
        "updated_at": now(),
    }


def on_order_paid(_: UnitOfWork, event: OrderPaid) -> None:
    """Refresh read models when an order is paid."""
    print(f"[Event.on_order_paid] order_id={event.order_id}")
    order = ORDERS[event.order_id]
    ORDER_VIEW[event.order_id] = {
        "id": order.id,
        "status": order.status,
        "items": [OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        "total_qty": order.total_qty(),
    }


def on_order_cancelled(_: UnitOfWork, event: OrderCancelled) -> None:
    """Refresh read models when an order is cancelled."""
    print(f"[Event.on_order_cancelled] order_id={event.order_id}")
    order = ORDERS[event.order_id]
    ORDER_VIEW[event.order_id] = {
        "id": order.id,
        "status": order.status,
        "items": [OrderItemIn(sku=item.sku, qty=item.qty) for item in order.items],
        "total_qty": order.total_qty(),
    }
    for item in order.items:
        inventory_item = INVENTORY[item.sku]
        AVAILABILITY_VIEW[item.sku] = {
            "sku": item.sku,
            "available": inventory_item.available,
            "reserved": inventory_item.reserved,
            "updated_at": now(),
        }


CommandHandler = Callable[[UnitOfWork, object], object | None]
EventHandler = Callable[[UnitOfWork, object], None]


class MessageBus:
    """Dispatch commands and events for the CQRS demo."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        command_handlers: dict[type, CommandHandler],
        event_handlers: dict[type, list[EventHandler]],
    ) -> None:
        """Store handler mappings and the unit-of-work factory."""
        print("[MessageBus.__init__] bus initialized")
        self.uow_factory = uow_factory
        self.command_handlers = command_handlers
        self.event_handlers = event_handlers

    def handle(self, message: object) -> object | None:
        """Dispatch a command through the registered handler."""
        print(f"[MessageBus.handle] message={type(message).__name__}")
        handler = self.command_handlers.get(type(message))
        if handler is None:
            raise KeyError(f"no handler for {type(message)}")
        uow = self.uow_factory()
        result = handler(uow, message)
        for event in uow.collect_events():
            self._publish(event)
        return result

    def _publish(self, event: object) -> None:
        """Publish an event to the registered listeners."""
        print(f"[MessageBus._publish] event={type(event).__name__}")
        handlers = self.event_handlers.get(type(event), [])
        for handler in handlers:
            uow = self.uow_factory()
            handler(uow, event)


def uow_factory() -> UnitOfWork:
    """Create a unit of work backed by module-level stores."""
    print("[Bus.uow_factory] creating unit of work")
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


@app.post("/products", response_model=ProductOut)
def create_product(p: ProductIn) -> ProductOut:
    """API endpoint: dispatch a create product command."""
    print("[API.create_product] request received")
    bus.handle(
        CreateProduct(sku=p.sku, name=p.name, price=p.price, specs=p.specs or {})
    )
    return p


@app.get("/products", response_model=list[ProductView])
def list_products() -> list[ProductView]:
    """API endpoint: list products from the read model."""
    print("[API.list_products] request received")
    return [ProductView(**payload) for payload in PRODUCT_VIEW.values()]


@app.post("/stock/receive", response_model=AvailabilityView)
def receive_stock(s: StockIn) -> AvailabilityView:
    """API endpoint: receive stock and update projections."""
    print(f"[API.receive_stock] sku={s.sku} qty={s.qty}")
    try:
        bus.handle(ReceiveStock(sku=s.sku, qty=s.qty))
    except KeyError as exc:
        raise HTTPException(404, "unknown SKU") from exc
    return AvailabilityView(**AVAILABILITY_VIEW[s.sku])


@app.get("/availability/{sku}", response_model=AvailabilityView)
def get_availability(sku: str) -> AvailabilityView:
    """API endpoint: read availability from the projection."""
    print(f"[API.get_availability] sku={sku}")
    payload = AVAILABILITY_VIEW.get(sku)
    if not payload:
        raise HTTPException(404, "not found")
    return AvailabilityView(**payload)


@app.post("/orders", response_model=OrderSummaryView, status_code=201)
def place_order(o: OrderIn) -> OrderSummaryView:
    """API endpoint: place an order via the command bus."""
    print(f"[API.place_order] customer_id={o.customer_id}")
    try:
        order = bus.handle(
            PlaceOrder(
                customer_id=o.customer_id,
                items=[OrderItem(**item.model_dump()) for item in o.items],
            )
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    assert isinstance(order, Order)
    return OrderSummaryView(**ORDER_VIEW[order.id])


@app.post("/orders/{order_id}/pay", response_model=OrderSummaryView)
def pay_order(order_id: str) -> OrderSummaryView:
    """API endpoint: mark an order as paid."""
    print(f"[API.pay_order] order_id={order_id}")
    try:
        bus.handle(PayOrder(order_id=order_id))
    except KeyError as exc:
        raise HTTPException(404, "order not found") from exc
    return OrderSummaryView(**ORDER_VIEW[order_id])


@app.post("/orders/{order_id}/cancel", response_model=OrderSummaryView)
def cancel_order(order_id: str) -> OrderSummaryView:
    """API endpoint: cancel an order."""
    print(f"[API.cancel_order] order_id={order_id}")
    try:
        bus.handle(CancelOrder(order_id=order_id))
    except KeyError as exc:
        raise HTTPException(404, "order not found") from exc
    return OrderSummaryView(**ORDER_VIEW[order_id])


@app.get("/orders/{order_id}", response_model=OrderSummaryView)
def get_order(order_id: str) -> OrderSummaryView:
    """API endpoint: read an order summary from the projection."""
    print(f"[API.get_order] order_id={order_id}")
    payload = ORDER_VIEW.get(order_id)
    if not payload:
        raise HTTPException(404, "order not found")
    return OrderSummaryView(**payload)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8004)
