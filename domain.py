from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class OrderItem:
    """Represent a single item within an order."""

    sku: str
    qty: int


@dataclass
class Order:
    """Aggregate multiple order items for a customer."""

    id: str
    customer_id: str
    items: list[OrderItem]
    status: str = "NEW"

    def total_qty(self) -> int:
        """Return the accumulated quantity for all order items."""
        return sum(item.qty for item in self.items)

    def mark_paid(self) -> None:
        """Transition the order to the paid state."""
        print(f"[Order.mark_paid] order_id={self.id}")
        if self.status != "NEW":
            raise ValueError("only NEW -> PAID allowed")
        self.status = "PAID"

    def cancel(self) -> None:
        """Cancel the order unless it has already been paid."""
        print(f"[Order.cancel] order_id={self.id}")
        if self.status == "PAID":
            raise ValueError("paid order cannot be canceled")
        self.status = "CANCELLED"


@dataclass
class Product:
    """Describe a product that can be ordered."""

    sku: str
    name: str
    price: float
    specs: dict[str, str] = field(default_factory=dict)


@dataclass
class InventoryItem:
    """Maintain reservation state for a product SKU."""

    sku: str
    available: int = 0
    reserved: int = 0
    version: int = 0

    def increase(self, qty: int) -> None:
        """Increase the available quantity by ``qty`` units."""
        print(f"[InventoryItem.increase] sku={self.sku} qty={qty}")
        assert qty >= 0
        self.available += qty
        self.version += 1

    def reserve(self, qty: int) -> None:
        """Reserve ``qty`` units for a pending order."""
        print(f"[InventoryItem.reserve] sku={self.sku} qty={qty}")
        assert qty >= 0
        if self.available < qty:
            raise ValueError("not enough stock")
        self.available -= qty
        self.reserved += qty
        self.version += 1

    def release(self, qty: int) -> None:
        """Return ``qty`` reserved units back to availability."""
        print(f"[InventoryItem.release] sku={self.sku} qty={qty}")
        assert qty >= 0
        if self.reserved < qty:
            raise ValueError("not enough reserved")
        self.reserved -= qty
        self.available += qty
        self.version += 1

    def commit(self, qty: int) -> None:
        """Commit ``qty`` reserved units because an order completed."""
        print(f"[InventoryItem.commit] sku={self.sku} qty={qty}")
        assert qty >= 0
        if self.reserved < qty:
            raise ValueError("not enough reserved")
        self.reserved -= qty
        self.version += 1
