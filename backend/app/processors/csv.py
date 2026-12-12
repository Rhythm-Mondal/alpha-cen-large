from __future__ import annotations

import csv
import io
import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ..llm import map_headers
from ..schemas import ExtractedInfo, ExtractedLineItem
from .errors import CsvParseError
from .fields import CRITICAL_INVOICE_FIELDS, INVOICE_FIELDS, LINE_ITEM_FIELDS

MAX_ROWS = 10_000
MAX_COLUMNS = 500


def process_csv(content: bytes) -> tuple[ExtractedInfo, bool]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvParseError("CSV must be UTF-8 encoded") from exc

    try:
        rows = _read_rows(text)
    except csv.Error as exc:
        raise CsvParseError(f"Malformed CSV: {exc}") from exc

    invoice_headers = _header_cells(rows[0] if rows else [])
    invoice_values = rows[1] if len(rows) > 1 else []
    line_headers = _header_cells(rows[2] if len(rows) > 2 else [])
    line_rows = rows[3:]

    invoice_counts = Counter(header for header in invoice_headers if header)
    line_counts = Counter(header for header in line_headers if header)
    invoice_mappable = [
        header
        for header in invoice_headers
        if header and invoice_counts[header] == 1
    ]
    line_mappable = [
        header
        for header in line_headers
        if header and line_counts[header] == 1
    ]

    mapping = map_headers(invoice_mappable, line_mappable)
    invoice_map, invoice_collision = _sanitize_mapping(
        mapping.invoice, invoice_mappable, INVOICE_FIELDS
    )
    line_map, line_collision = _sanitize_mapping(
        mapping.line_items, line_mappable, LINE_ITEM_FIELDS
    )

    invoice_extras: dict[str, str] = {}
    invoice_data: dict[str, Any] = {}
    parse_failures = False

    for index, header in enumerate(invoice_headers):
        if not header:
            continue
        raw = _cell(invoice_values, index)
        target = invoice_map.get(header)
        if target is None:
            if raw:
                invoice_extras[_extra_key(header, index, invoice_counts)] = raw
            continue
        if not raw:
            continue
        try:
            invoice_data[target] = _parse_invoice_value(target, raw)
        except ValueError:
            parse_failures = True
            invoice_extras[_extra_key(header, index, invoice_counts)] = raw

    line_items: list[ExtractedLineItem] = []
    if any(line_headers):
        for row in line_rows:
            if not any(cell.strip() for cell in row):
                continue

            line_extras: dict[str, str] = {}
            line_data: dict[str, Any] = {}
            for index, header in enumerate(line_headers):
                if not header:
                    continue
                raw = _cell(row, index)
                target = line_map.get(header)
                if target is None:
                    if raw:
                        line_extras[_extra_key(header, index, line_counts)] = raw
                    continue
                if not raw:
                    continue
                try:
                    line_data[target] = _parse_line_item_value(target, raw)
                except ValueError:
                    parse_failures = True
                    line_extras[_extra_key(header, index, line_counts)] = raw

            line_items.append(ExtractedLineItem(**line_data, extras=line_extras))

    invoice = ExtractedInfo(
        **invoice_data,
        extras=invoice_extras,
        line_items=line_items,
    )
    critical_missing = any(
        getattr(invoice, field) is None for field in CRITICAL_INVOICE_FIELDS
    )
    require_review = (
        critical_missing
        or parse_failures
        or invoice_collision
        or line_collision
    )
    return invoice, require_review


def _read_rows(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    reader = csv.reader(io.StringIO(text))
    for row in reader:
        if len(row) > MAX_COLUMNS:
            raise CsvParseError(f"CSV has more than {MAX_COLUMNS} columns")
        rows.append(row)
        if len(rows) > MAX_ROWS:
            raise CsvParseError(f"CSV has more than {MAX_ROWS} rows")
    return rows


def _header_cells(row: list[str]) -> list[str]:
    return [cell.strip() for cell in row]


def _cell(row: list[str], index: int) -> str:
    return row[index].strip() if index < len(row) else ""


def _extra_key(header: str, index: int, counts: Counter[str]) -> str:
    if counts.get(header, 0) > 1:
        return f"{header} [col {index + 1}]"
    return header


def _sanitize_mapping(
    raw_mapping: dict[str, str],
    headers: list[str],
    allowed: set[str],
) -> tuple[dict[str, str], bool]:
    folded = {header.casefold(): header for header in headers}
    resolved: dict[str, str] = {}

    for raw_header, target in raw_mapping.items():
        if not isinstance(raw_header, str) or not isinstance(target, str):
            continue
        header = folded.get(raw_header.strip().casefold())
        normalized_target = target.strip().lower()
        if header is None or normalized_target not in allowed:
            continue
        resolved[header] = normalized_target

    target_counts = Counter(resolved.values())
    collisions = {
        target for target, count in target_counts.items() if count > 1
    }
    if collisions:
        resolved = {
            header: target
            for header, target in resolved.items()
            if target not in collisions
        }

    return resolved, bool(collisions)


def _parse_invoice_value(target: str, raw: str) -> Any:
    if target == "invoice_date":
        return _parse_date(raw)
    if target in {"subtotal", "tax", "total"}:
        return _parse_decimal(raw)
    return raw


def _parse_line_item_value(target: str, raw: str) -> Any:
    if target == "order":
        return _parse_int(raw)
    if target in {"quantity", "unit_price", "tax", "total_price"}:
        return _parse_decimal(raw)
    return raw


def _parse_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError("not an ISO date") from exc


def _parse_decimal(raw: str) -> Decimal:
    value = raw.strip()
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1]

    value = re.sub(r"[^\d.\-+]", "", value)
    if value in {"", "-", "+", ".", "-.", "+."}:
        raise ValueError("not a number")

    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("not a number") from exc

    return -number if negative else number


def _parse_int(raw: str) -> int:
    number = _parse_decimal(raw)
    if number != number.to_integral_value():
        raise ValueError("not an integer")
    return int(number)
