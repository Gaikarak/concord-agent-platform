"""Observability: structured logs, request timings, Prometheus-text metrics, optional OpenTelemetry spans."""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager

log = logging.getLogger("regdoc")

try:  # spans are a no-op unless an OTel SDK/exporter is configured
    from opentelemetry import trace

    _tracer = trace.get_tracer("regdoc")
except Exception:  # pragma: no cover
    _tracer = None


class Metrics:
    BUCKETS = (50, 100, 250, 500, 1000, 2500, 5000)

    def __init__(self):
        self.lock = threading.Lock()
        self.counts: dict[str, int] = {}
        self.hist = [0] * (len(self.BUCKETS) + 1)
        self.sum_ms = 0.0

    def inc(self, name: str, n: int = 1):
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + n

    def observe(self, ms: float):
        with self.lock:
            self.sum_ms += ms
            for i, b in enumerate(self.BUCKETS):
                if ms <= b:
                    self.hist[i] += 1
                    break
            else:
                self.hist[-1] += 1

    def prometheus(self) -> str:
        with self.lock:
            lines = [f"regdoc_{k}_total {v}" for k, v in sorted(self.counts.items())]
            cum = 0
            for b, h in zip(self.BUCKETS, self.hist):
                cum += h
                lines.append(f'regdoc_ask_latency_ms_bucket{{le="{b}"}} {cum}')
            cum += self.hist[-1]
            lines += [
                f'regdoc_ask_latency_ms_bucket{{le="+Inf"}} {cum}',
                f"regdoc_ask_latency_ms_sum {self.sum_ms:.1f}",
                f"regdoc_ask_latency_ms_count {cum}",
            ]
            return "\n".join(lines) + "\n"


METRICS = Metrics()


@contextmanager
def span(name: str, timings: dict | None = None, **attrs):
    t0 = time.perf_counter()
    cm = _tracer.start_as_current_span(name) if _tracer else None
    sp = cm.__enter__() if cm else None
    try:
        if sp:
            for k, v in attrs.items():
                sp.set_attribute(k, v)
        yield
    finally:
        ms = (time.perf_counter() - t0) * 1000
        if timings is not None:
            timings[name] = round(ms, 2)
        if cm:
            cm.__exit__(None, None, None)


def log_event(**kw):
    log.info(json.dumps(kw, default=str))
