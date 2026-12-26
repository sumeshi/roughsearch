"""Exact JSON terms and lexicographically sortable numeric and temporal terms."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

Scalar = str | int | float | bool | None
Metadata = Mapping[str, Scalar]
Condition = Mapping[str, int | float | str | Sequence[Scalar]]
Filters = Mapping[str, Scalar | Condition]
EncodedFilters = tuple[list[list[str]], list[tuple[str, str]]]

_TIMESTAMP = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.([0-9]{1,9}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def field_prefix(key: str) -> str:
    if not isinstance(key, str) or not key:
        raise ValueError("metadata keys must be non-empty strings")
    return "[" + json.dumps(key, ensure_ascii=False) + ", "


def _number(value: float) -> str:
    # Compare int and float on the same decimal scale, including integers
    # above 2**53. Terminate before 0 (after 9 for negatives) to order 1 < 1.01.
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("range bounds must be finite")
    if not value:
        return "1"
    decimal = Decimal(str(value))
    exponent = decimal.adjusted() + 10000
    digits = "".join(map(str, decimal.as_tuple().digits)).rstrip("0")
    if value < 0:
        return (
            f"0{99999 - exponent:05}" + "".join(str(9 - int(c)) for c in digits) + ":"
        )
    return f"2{exponent:05}{digits}/"


def _sortable(value: Scalar) -> tuple[str, str] | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "n", _number(value)
    if isinstance(value, str) and len(value) == 10:
        try:
            if date.fromisoformat(value).isoformat() == value:
                return "d", value
        except ValueError:
            pass
    if (
        isinstance(value, str)
        and 20 <= len(value) <= 35
        and (match := _TIMESTAMP.fullmatch(value))
    ):
        seconds, fraction, zone = match.groups("")
        try:
            utc = datetime.fromisoformat(seconds + zone).astimezone(UTC)
        except ValueError, OverflowError:
            return None
        # Keep the fraction separate to preserve sub-microsecond precision.
        return "t", utc.isoformat()[:19] + fraction.ljust(9, "0")
    return None


def _exact(prefix: str, value: Scalar) -> str:
    if value is not None and type(value) not in (str, int, float, bool):
        raise TypeError("metadata values must be JSON scalars")
    return prefix + json.dumps(value, ensure_ascii=False, allow_nan=False) + "]"


def metadata_terms(values: Metadata | None) -> tuple[list[str], list[str]]:
    exact: list[str] = []
    ranges: list[str] = []
    if values is not None:
        if not isinstance(values, Mapping):
            raise TypeError("metadata must be a mapping")
        for key, value in values.items():
            prefix = field_prefix(key)
            exact.append(_exact(prefix, value))
            if sortable := _sortable(value):
                kind, encoded = sortable
                ranges.append(prefix + kind + encoded)
    return sorted(exact), ranges


def _bounds(prefix: str, spec: Condition) -> tuple[str, str]:
    if (
        not spec
        or set(spec) - {"gt", "gte", "lt", "lte"}
        or {"gt", "gte"} <= spec.keys()
        or {"lt", "lte"} <= spec.keys()
    ):
        raise ValueError("use one or both of gt/gte and lt/lte")
    kind = None
    low = ""
    high = "\x7f"
    for op, value in spec.items():
        sortable = _sortable(value) if isinstance(value, (int, float, str)) else None
        if sortable is None or (kind is not None and kind != sortable[0]):
            raise ValueError(
                "range bounds must be of one type: numbers, ISO dates or timestamps with timezone"
            )
        kind, text = sortable
        if op.startswith("g"):
            low = text + ("\x7f" if op == "gt" else "")
        else:
            high = text + ("\x7f" if op == "lte" else "")
    if low >= high:
        raise ValueError("empty or inverted range")
    assert kind is not None
    return prefix + kind + low, prefix + kind + high


def filter_terms(values: Filters | None) -> EncodedFilters:
    exact: list[list[str]] = []
    ranges: list[tuple[str, str]] = []
    if values is not None:
        if not isinstance(values, Mapping):
            raise TypeError("filters must be a mapping")
        for key, value in values.items():
            prefix = field_prefix(key)
            if not isinstance(value, Mapping):
                exact.append([_exact(prefix, value)])
            elif "in" in value:
                options = value["in"]
                if (
                    len(value) != 1
                    or not isinstance(options, Sequence)
                    or isinstance(options, (str, bytes, bytearray))
                ):
                    raise ValueError("use 'in' alone with a sequence of JSON scalars")
                exact.append(sorted({_exact(prefix, item) for item in options}))
            else:
                ranges.append(_bounds(prefix, value))
    return sorted(exact), sorted(ranges)
