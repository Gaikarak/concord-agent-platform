"""AST validation: reject known-dangerous constructs BEFORE execution.
This is a tripwire and a source of readable denials for the agent - NOT the security
boundary. The boundary is the container (no network, read-only fs, caps dropped, cgroup limits)."""

import ast
from dataclasses import dataclass

DEFAULT_IMPORTS = frozenset(
    {
        "math",
        "statistics",
        "json",
        "re",
        "itertools",
        "functools",
        "collections",
        "dataclasses",
        "datetime",
        "decimal",
        "fractions",
        "random",
        "string",
        "typing",
        "heapq",
        "bisect",
    }
)
BANNED_NAMES = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "memoryview",
        "help",
        "exit",
        "quit",
        "__builtins__",
        "__loader__",
        "__spec__",
        "type",
        "super",
        "dir",
        "classmethod",
        "staticmethod",
        "property",
    }
)
MAX_SOURCE, MAX_NODES, MAX_DEPTH = 20_000, 4_000, 40


@dataclass
class Violation:
    line: int
    rule: str
    detail: str


def validate(source: str, allowed_imports=DEFAULT_IMPORTS) -> list[Violation]:
    if len(source) > MAX_SOURCE:
        return [Violation(0, "size", f"source > {MAX_SOURCE} chars")]
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        return [Violation(getattr(e, "lineno", 0) or 0, "syntax", type(e).__name__)]
    v: list[Violation] = []
    nodes = 0

    def walk(node, depth):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES:
            return
        if depth > MAX_DEPTH:
            v.append(Violation(getattr(node, "lineno", 0), "depth", "AST too deep"))
            return
        ln = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in allowed_imports:
                    v.append(Violation(ln, "import", a.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in allowed_imports:
                v.append(Violation(ln, "import", node.module or "relative"))
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            v.append(Violation(ln, "dunder-attr", node.attr))  # blocks ().__class__.__bases__ ... chains
        elif isinstance(node, ast.Name) and (
            node.id in BANNED_NAMES or (node.id.startswith("__") and node.id.endswith("__"))
        ):
            v.append(Violation(ln, "banned-name", node.id))
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in BANNED_NAMES | {"__class__", "__subclasses__"}
        ):
            v.append(Violation(ln, "banned-string", node.value))  # blocks getattr-by-string / lookup tricks
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            v.append(Violation(ln, "scope", type(node).__name__))
        for c in ast.iter_child_nodes(node):
            walk(c, depth + 1)

    try:
        walk(tree, 0)
    except RecursionError:
        v.append(Violation(0, "depth", "recursion while validating"))
    if nodes > MAX_NODES:
        v.append(Violation(0, "size", f"> {MAX_NODES} AST nodes"))
    return v
