"""LLM access. Everything goes through the thrift gateway (cache, tier routing, breakers, cost accounting).

Providers behind the gateway:
  * RenderProvider: deterministic, runs with no network. It renders the report from the structured FACTS block the
    platform puts in every prompt. This is what makes the whole platform (and its eval gate) reproducible offline.
  * OpenAICompatProvider: used first when LLM_API_KEY / OPENROUTER_API_KEY is set; RenderProvider stays as failover,
    so a provider outage degrades to the deterministic report instead of an error.
"""

from __future__ import annotations

import json
import os

from gateway.cache import SemanticCache
from gateway.core import Gateway
from gateway.providers import Completion, OpenAICompatProvider

FACTS_MARK = "FACTS_JSON:"


class RenderProvider:
    name = "render-offline"

    def __init__(self, name: str = "render-offline"):
        self.name = name

    def complete(self, prompt: str) -> Completion:
        facts = json.loads(prompt.split(FACTS_MARK, 1)[1].strip().splitlines()[0])
        return Completion(render_report(facts), max(1, len(prompt) // 4), 60)


def render_report(f: dict) -> str:
    src = ", ".join(f.get("sources", [])) or "no source"
    if f["kind"] == "qa":
        return (
            f["answer"]
            if not f.get("abstained")
            else "No answer: the indexed regulations do not cover this question."
        )
    verdict = "COMPLIANT" if f["compliant"] else "NON-COMPLIANT"
    base = (
        f"{f['title']}: {verdict}. {f['basis']} requires at least {f['required_months']} months; "
        f"the stated practice is {f['actual_months']} months"
    )
    tail = "." if f["compliant"] else f" (shortfall {f['shortfall_months']} months)."
    return f"{base}{tail} Sources: {src}."


def build_gateway() -> Gateway:
    key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
    providers: dict[str, list] = {}
    for tier in ("small", "medium", "large"):
        chain = []
        if key:
            base = os.environ.get("LLM_BASE_URL", "https://openrouter.ai/api/v1")
            model = os.environ.get(f"LLM_MODEL_{tier.upper()}") or os.environ.get(
                "LLM_MODEL", "openai/gpt-4o-mini"
            )
            chain.append(OpenAICompatProvider(f"{tier}-remote", base, key, model))
        chain.append(RenderProvider(f"{tier}-render"))
        providers[tier] = chain
    return Gateway(providers, cache=SemanticCache(threshold=0.95, ttl_s=3600))


def report_prompt(facts: dict) -> str:
    return (
        "Write a two-sentence compliance summary for a quality manager. Use only the facts below.\n"
        f"{FACTS_MARK} {json.dumps(facts, sort_keys=True)}\n"
    )
