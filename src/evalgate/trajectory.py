from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict


@dataclass
class Call:
    tool: str
    args: dict
    group: int = 0  # calls sharing a group are independent: order inside the group is not graded


@dataclass
class Trajectory:
    id: str
    task: dict
    calls: list[Call] = field(default_factory=list)
    final: str = ""

    def dumps(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def loads(cls, s: str) -> Trajectory:
        d = json.loads(s)
        return cls(d["id"], d["task"], [Call(**c) for c in d["calls"]], d["final"])


def save(path, trajs):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for t in trajs:
            f.write(t.dumps() + "\n")


def load(path) -> list[Trajectory]:
    with open(path, encoding="utf-8") as f:
        return [Trajectory.loads(l) for l in f if l.strip()]


class Tools:
    """Instrumented tool belt: every call the agent makes is recorded; that IS the trajectory."""

    def __init__(self, world: dict):
        self.world, self.calls, self._group = world, [], 0

    def parallel(self):
        self._group += 1
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._group += 1

    def _rec(self, tool, **args):
        self.calls.append(Call(tool, args, self._group))

    def lookup_order(self, order_id):
        self._rec("lookup_order", order_id=order_id)
        return self.world["orders"].get(order_id)

    def lookup_customer(self, customer_id):
        self._rec("lookup_customer", customer_id=customer_id)
        return self.world["customers"].get(customer_id)

    def check_policy(self, order_id):
        self._rec("check_policy", order_id=order_id)
        o = self.world["orders"].get(order_id)
        return bool(o and o["days_ago"] <= 30)

    def issue_refund(self, order_id, amount):
        self._rec("issue_refund", order_id=order_id, amount=amount)
        return {"ok": True}

    def send_email(self, to, body):
        self._rec("send_email", to=to, body=body)
        return {"ok": True}

    def calc(self, expr):
        self._rec("calc", expr=expr)
        return eval(
            expr, {"__builtins__": {}}, {}
        )  # fixed trusted arithmetic strings from task templates only
