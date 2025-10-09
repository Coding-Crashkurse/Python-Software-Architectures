from __future__ import annotations

from dataclasses import dataclass

from domain import OrderItem


@dataclass
class CreateProduct:
    sku: str
    name: str
    price: float
    specs: dict[str, str]


@dataclass
class ReceiveStock:
    sku: str
    qty: int


@dataclass
class PlaceOrder:
    customer_id: str
    items: list[OrderItem]


@dataclass
class PayOrder:
    order_id: str


@dataclass
class CancelOrder:
    order_id: str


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
