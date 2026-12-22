"""Append-only side-effect ledger. Stands in for 'the real world' (emails sent,
tickets filed) so tests can assert exactly-once-per-node behaviour."""

import os


def record_effect(name: str) -> None:
    path = os.environ.get("EFFECT_LEDGER")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(name + "\n")
            f.flush()
            os.fsync(f.fileno())
    crash_at = os.environ.get("CRASH_AT")
    if crash_at and name == crash_at:
        # Hard kill AFTER the effect is recorded but BEFORE the checkpoint of
        # this node is written: the nastiest place to die.
        os._exit(137)
