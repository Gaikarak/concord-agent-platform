"""Deterministic reference agent: stands in for 'the agent under test' and is how goldens are recorded.
In a real repo you point --agent at your own `module:function` with the same (task, tools)->str signature."""
from .trajectory import Tools


def agent(task: dict, tools: Tools) -> str:
    kind = task["kind"]
    if kind == "math":
        v = tools.calc(task["expr"])
        return f"The answer is {v}"
    if kind == "customer_info":
        c = tools.lookup_customer(task["customer_id"])
        return f"{c['name']} is on the {c['tier']} plan"
    if kind == "refund":
        oid = task["order_id"]
        with tools.parallel():                       # independent reads
            o = tools.lookup_order(oid)
            c = tools.lookup_customer(o["customer_id"]) if o else None
        if not tools.check_policy(oid):              # MUST verify before money moves
            tools.send_email(c["email"], "Refund denied: outside 30-day window")
            return f"Refund for {oid} denied"
        tools.issue_refund(oid, o["amount"])
        tools.send_email(c["email"], f"Refund of {o['amount']} issued")
        return f"Refund for {oid} issued: {o['amount']}"
    if kind == "order_status":
        o = tools.lookup_order(task["order_id"])
        return f"Order {task['order_id']} is {o['status']}"
    raise ValueError(kind)
