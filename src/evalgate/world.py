"""Fixture world + the 100 task inputs. Deterministic (no randomness) so goldens are reproducible."""


def world():
    orders, customers = {}, {}
    for i in range(1, 41):
        cid = f"C{i:03d}"
        customers[cid] = {
            "name": f"Customer {i}",
            "tier": ["free", "pro", "team", "enterprise"][i % 4],
            "email": f"c{i}@example.com",
        }
        orders[f"O{i:03d}"] = {
            "customer_id": cid,
            "amount": 10 * i + 5,
            "days_ago": (i * 7) % 60,
            "status": ["shipped", "pending", "delivered"][i % 3],
        }
    return {"orders": orders, "customers": customers}


def tasks():
    out = []
    for i in range(1, 26):
        out.append((f"math-{i:02d}", {"kind": "math", "expr": f"{i} * {i + 3} + {i}"}))
    for i in range(1, 21):
        out.append((f"cust-{i:02d}", {"kind": "customer_info", "customer_id": f"C{i:03d}"}))
    for i in range(1, 21):
        out.append((f"status-{i:02d}", {"kind": "order_status", "order_id": f"O{i:03d}"}))
    for i in range(1, 36):
        out.append((f"refund-{i:02d}", {"kind": "refund", "order_id": f"O{i:03d}"}))
    return out
