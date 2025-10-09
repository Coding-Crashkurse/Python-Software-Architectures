"""Command-line client for exercising the demo services.

Run `python client.py` to target an architecture example.
"""

import argparse
import json
from typing import Any

import requests


def main() -> None:
    """Run an end-to-end client flow against a selected service port."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8004, help="Service port")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--sku", type=str, default="LAP-001")
    parser.add_argument("--qty", type=int, default=2)
    args = parser.parse_args()

    base = f"http://{args.host}:{args.port}"
    print(f"[Client.main] target={base}")

    def post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Issue an HTTP POST request and return the JSON payload."""
        print(f"[Client.post] path={path} payload={payload}")
        response = requests.post(base + path, json=payload, timeout=10)
        print(f"[Client.post] status={response.status_code}")
        if response.status_code >= 400:
            raise SystemExit(
                f"POST {path} failed {response.status_code}: {response.text}"
            )
        data = response.json()
        print(json.dumps(data, indent=2))
        return data

    def get(path: str) -> dict[str, Any]:
        """Issue an HTTP GET request and return the JSON payload."""
        print(f"[Client.get] path={path}")
        response = requests.get(base + path, timeout=10)
        print(f"[Client.get] status={response.status_code}")
        if response.status_code >= 400:
            raise SystemExit(
                f"GET {path} failed {response.status_code}: {response.text}"
            )
        data = response.json()
        print(json.dumps(data, indent=2))
        return data

    product = {
        "sku": args.sku,
        "name": "Laptop 13 Pro",
        "price": 1299.0,
        "specs": {"ram": "16GB", "weight": "1.3kg"},
    }
    post("/products", product)

    stock = {"sku": args.sku, "qty": max(args.qty, 5)}
    post("/stock/receive", stock)

    order = {
        "customer_id": "CUST-1",
        "items": [{"sku": args.sku, "qty": args.qty}],
        "shipping_address": {
            "street": "Example St 1",
            "zip": "10115",
            "city": "Berlin",
        },
    }
    created = post("/orders", order)
    order_id = created["id"]

    post(f"/orders/{order_id}/pay", {})
    get(f"/availability/{args.sku}")
    get(f"/orders/{order_id}")


if __name__ == "__main__":
    main()
