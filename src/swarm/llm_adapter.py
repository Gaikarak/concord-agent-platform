"""Wrap any text->text LLM callable as a typed agent: JSON in a schema, validate,
bounded repair loop, then fail loud. The model may talk in prose; the system never consumes it."""

import json
from typing import TypeVar
from collections.abc import Callable

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class SchemaFailure(Exception):
    pass


def typed_call(llm: Callable[[str], str], prompt: str, model: type[T], max_repairs: int = 2) -> T:
    schema = json.dumps(model.model_json_schema())
    msg = f"{prompt}\n\nRespond with ONLY JSON matching this schema:\n{schema}"
    last = ""
    for attempt in range(max_repairs + 1):
        raw = llm(msg if attempt == 0 else f"{msg}\n\nYour previous output was invalid: {last}\nFix it.")
        try:
            text = raw.strip().removeprefix("```json").removesuffix("```").strip()
            return model.model_validate_json(text)
        except (ValidationError, ValueError) as e:
            last = str(e)[:400]
    raise SchemaFailure(f"{model.__name__} still invalid after {max_repairs} repairs: {last}")
