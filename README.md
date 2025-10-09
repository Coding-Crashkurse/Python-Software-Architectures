Python Architecture Patterns Demos
Incremental FastAPI/DDD playground layering richer architectural patterns over a shared order management domain.

Files
00_minimal_api.py - Baseline FastAPI app with module-level dicts and inline business rules, establishing the raw product/stock/order flow.
01_domain_model.py - Builds on 00 by moving behaviour into domain entities so the routes delegate invariants and state transitions.
02_service_layer_uow.py - Adds an application service layer plus a UnitOfWork so HTTP handlers orchestrate through services and capture domain events.
03_message_bus_sync.py - Introduces a synchronous message bus that routes commands/events, decoupling transport and enabling subscribers.
04_cqrs_sync.py - Extends the bus with read-side projections to illustrate CQRS, keeping queries independent from write models.
domain.py - Shared entities for orders, inventory, and products with logging that underpins every architectural variant.
persistence.py - In-memory repositories and UnitOfWork implementation reused once services and the bus enter the picture.
messages.py - Command/event dataclasses that make interactions with the service layer and bus explicit.
schemas.py - Pydantic request/response models reused by each API and the CLI client for consistent IO contracts.
client.py - CLI happy-path client that seeds data and walks an order lifecycle against any chosen service port.
main.py - Tiny package entry point printing a greeting to verify installation.

Prerequisites
Python 3.13+
uv
Optional: .env for any environment variables you add later.

Install
uv sync

Run
# Minimal API (port 8000)
uv run python 00_minimal_api.py

# Domain model API (port 8001)
uv run python 01_domain_model.py

# Service layer + UoW (port 8002)
uv run python 02_service_layer_uow.py

# Message bus (port 8003)
uv run python 03_message_bus_sync.py

# CQRS projections (port 8004)
uv run python 04_cqrs_sync.py

# CLI client hitting any service
uv run python client.py --port 8004

What this demonstrates
Progressive layering from naive handlers to domain model, service layer, bus, and CQRS projections.
Shared domain core and infrastructure reused across every architecture step.
Synchronous message dispatch and read-model projections illustrating how events feed derived views.
