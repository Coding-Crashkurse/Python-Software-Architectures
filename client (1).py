
"""
client.py
---------
Simple HTTP client that creates a product, books stock, places and pays an order.
Usage:
  python client.py --port 8000|8001|8002|8003|8004
"""
import argparse
import json
from typing import Any, Dict
import requests

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8004, help="Service port")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--sku", type=str, default="LAP-001")
    parser.add_argument("--qty", type=int, default=2)
    args = parser.parse_args()

    base = f"http://{args.host}:{args.port}"
    print(f"[CLIENT] Target {base}")

    def post(path: str, payload: Dict[str, Any]):
        print(f"[CLIENT] POST {path} -> {payload}")
        r = requests.post(base + path, json=payload, timeout=10)
        print(f"[CLIENT] <-- {r.status_code}")
        if r.status_code >= 400:
            raise SystemExit(f"POST {path} failed {r.status_code}: {r.text}")
        print(json.dumps(r.json(), indent=2))
        return r.json()

    def get(path: str):
        print(f"[CLIENT] GET {path}")
        r = requests.get(base + path, timeout=10)
        print(f"[CLIENT] <-- {r.status_code}")
        if r.status_code >= 400:
            raise SystemExit(f"GET {path} failed {r.status_code}: {r.text}")
        print(json.dumps(r.json(), indent=2))
        return r.json()

    product = {"sku": args.sku, "name": "Laptop 13 Pro", "price": 1299.0, "specs": {"ram": "16GB", "weight": "1.3kg"}}
    post("/products", product)

    stock = {"sku": args.sku, "qty": max(args.qty, 5)}
    post("/stock/receive", stock)

    order = {"customer_id": "CUST-1", "items": [{"sku": args.sku, "qty": args.qty}], "shipping_address": {"street": "Example St 1", "zip": "10115", "city": "Berlin"}}
    created = post("/orders", order)
    order_id = created["id"]

    post(f"/orders/{order_id}/pay", {})
    get(f"/availability/{args.sku}")
    get(f"/orders/{order_id}")

if __name__ == "__main__":
    main()
