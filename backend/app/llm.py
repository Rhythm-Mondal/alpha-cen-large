from __future__ import annotations

import json
import re
from typing import Any

from litellm import completion
from pydantic import BaseModel, Field, ValidationError

from .config import get_settings
from .processors.errors import LLMConfigurationError, LLMMappingError


class HeaderMapping(BaseModel):
    invoice: dict[str, str] = Field(default_factory=dict)
    line_items: dict[str, str] = Field(default_factory=dict)


def map_headers(
    invoice_headers: list[str], line_item_headers: list[str]
) -> HeaderMapping:
    if not invoice_headers and not line_item_headers:
        return HeaderMapping()

    settings = get_settings()
    if not settings.llm_model:
        raise LLMConfigurationError("LLM_MODEL is not configured")

    try:
        response = completion(
            model=settings.llm_model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You map CSV headers to a fixed set of invoice fields. "
                        "Return only valid JSON."
                    ),
                },
                {"role": "user", "content": _build_prompt(invoice_headers, line_item_headers)},
            ],
            max_tokens=2000,
            timeout=60,
            num_retries=2,
        )
    except Exception as exc:
        raise LLMMappingError(
            "LLM request failed",
            error_type=type(exc).__name__,
            error=str(exc),
        ) from exc

    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError) as exc:
        raise LLMMappingError("LLM response was empty") from exc

    if not isinstance(content, str) or not content.strip():
        raise LLMMappingError("LLM returned no text")

    payload = _extract_json(content)
    if not isinstance(payload, dict):
        raise LLMMappingError("LLM returned a non-object mapping")

    normalized = {
        "invoice": payload.get("invoice") or {},
        "line_items": payload.get("line_items") or {},
    }
    try:
        return HeaderMapping.model_validate(normalized)
    except ValidationError as exc:
        raise LLMMappingError(
            "LLM returned an invalid mapping",
            errors=[str(error) for error in exc.errors()],
        ) from exc


def _build_prompt(invoice_headers: list[str], line_item_headers: list[str]) -> str:
    return "\n".join(
        [
            "Map these CSV headers to the allowed invoice fields.",
            "",
            f"Invoice headers (row 1): {json.dumps(invoice_headers)}",
            "Allowed invoice fields:",
            "- invoice_number: unique invoice identifier (not a PO or order number)",
            "- invoice_date: invoice issue date",
            "- supplier_name: vendor or supplier name",
            "- subtotal: amount before tax",
            "- tax: tax amount",
            "- total: final invoice total",
            "- currency: currency code or symbol",
            "",
            f"Line-item headers (row 3): {json.dumps(line_item_headers)}",
            "Allowed line-item fields:",
            "- order: line number",
            "- description: item description",
            "- quantity: quantity",
            "- unit: unit of measure",
            "- unit_price: price per unit",
            "- tax: line tax amount",
            "- total_price: line total",
            "",
            "Rules:",
            "- Only map a header when it clearly matches one allowed field.",
            "- Never map two headers to the same field.",
            "- Omit ambiguous or unknown headers.",
            "- Headers are the only input; do not invent values.",
            "- Return JSON only, exactly this shape:",
            '{"invoice": {"<header>": "<field>"}, "line_items": {"<header>": "<field>"}}',
        ]
    )


def _extract_json(text: str) -> Any:
    value = text.strip()
    fenced = re.match(
        r"^```(?:json)?\s*(.*?)\s*```$", value, re.DOTALL | re.IGNORECASE
    )
    if fenced:
        value = fenced.group(1).strip()

    try:
        return json.loads(value)
    except json.JSONDecodeError:
        start = value.find("{")
        end = value.rfind("}")
        if start == -1 or end <= start:
            raise LLMMappingError("LLM response was not valid JSON") from None
        try:
            return json.loads(value[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMMappingError("LLM response was not valid JSON") from exc
