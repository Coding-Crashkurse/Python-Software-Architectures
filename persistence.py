from __future__ import annotations

from collections.abc import Iterable

from domain import InventoryItem, Order, Product


class ProductRepository:
    """Provide CRUD access to product aggregates."""

    def __init__(self, data: dict[str, Product]) -> None:
        """Store a reference to the shared product dictionary."""
        print("[ProductRepository.__init__] initialized product store")
        self.data = data

    def add(self, product: Product) -> None:
        """Add or update a product entity."""
        print(f"[ProductRepository.add] sku={product.sku}")
        self.data[product.sku] = product

    def get(self, sku: str) -> Product | None:
        """Retrieve a product by SKU if present."""
        print(f"[ProductRepository.get] sku={sku}")
        return self.data.get(sku)

    def list(self) -> Iterable[Product]:
        """Return all known products."""
        print("[ProductRepository.list] returning products")
        return list(self.data.values())


class InventoryRepository:
    """Persist inventory projections for each SKU."""

    def __init__(self, data: dict[str, InventoryItem]) -> None:
        """Store a reference to the shared inventory dictionary."""
        print("[InventoryRepository.__init__] initialized inventory store")
        self.data = data

    def get(self, sku: str) -> InventoryItem | None:
        """Return the inventory entity for a SKU if available."""
        print(f"[InventoryRepository.get] sku={sku}")
        return self.data.get(sku)

    def add(self, inventory_item: InventoryItem) -> None:
        """Persist the provided inventory entity."""
        print(f"[InventoryRepository.add] sku={inventory_item.sku}")
        self.data[inventory_item.sku] = inventory_item


class OrderRepository:
    """Manage order aggregates inside the Unit Of Work."""

    def __init__(self, data: dict[str, Order]) -> None:
        """Store a reference to the shared order dictionary."""
        print("[OrderRepository.__init__] initialized order store")
        self.data = data

    def add(self, order: Order) -> None:
        """Persist a new order aggregate."""
        print(f"[OrderRepository.add] order_id={order.id}")
        self.data[order.id] = order

    def get(self, order_id: str) -> Order | None:
        """Retrieve an order by identifier if found."""
        print(f"[OrderRepository.get] order_id={order_id}")
        return self.data.get(order_id)


class UnitOfWork:
    """Coordinate repository access and domain events for a request."""

    def __init__(
        self,
        products: dict[str, Product],
        inventory: dict[str, InventoryItem],
        orders: dict[str, Order],
    ) -> None:
        """Build repositories backed by the supplied stores."""
        print("[UnitOfWork.__init__] repositories ready")
        self.products = ProductRepository(products)
        self.inventory = InventoryRepository(inventory)
        self.orders = OrderRepository(orders)
        self._events: list[object] = []
        self._committed = False

    def collect_events(self) -> list[object]:
        """Return and clear the accumulated domain events."""
        print("[UnitOfWork.collect_events] collecting events")
        events, self._events = self._events, []
        return events

    def add_event(self, event: object) -> None:
        """Track a newly produced domain event."""
        print(f"[UnitOfWork.add_event] event={type(event).__name__}")
        self._events.append(event)

    def commit(self) -> None:
        """Mark the unit of work as committed."""
        print("[UnitOfWork.commit] committed")
        self._committed = True

    def rollback(self) -> None:
        """Clear pending events without mutating the repositories."""
        print("[UnitOfWork.rollback] rolling back")
        self._events.clear()
        self._committed = False
