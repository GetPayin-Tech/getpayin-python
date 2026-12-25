"""Map the raw answers of the products and customers calls onto the result types."""

from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence, TypeVar

from .record_types import Money, Page, PageMeta, StatsRange

R = TypeVar("R")
T = TypeVar("T")

__all__ = ["map_money", "map_page", "map_range", "map_series"]


def map_range(raw: Mapping[str, Any]) -> StatsRange:
    return StatsRange(from_=raw.get("from"), to=raw.get("to"), timezone=raw["timezone"])


def map_money(raw: Sequence[Mapping[str, Any]] | None) -> list[Money]:
    return [Money(currency=entry["currency"], amount=entry["amount"]) for entry in raw or []]


def map_page(answer: Mapping[str, Any], mapper: Callable[[Any], T]) -> Page[T]:
    meta = answer["meta"]

    return Page(
        data=[mapper(record) for record in answer.get("data") or []],
        meta=PageMeta(
            current_page=meta["current_page"],
            last_page=meta["last_page"],
            per_page=meta["per_page"],
            total=meta["total"],
        ),
    )


def map_series(raw: Sequence[R] | None, mapper: Callable[[R], T]) -> list[T] | None:
    """Map an optional series, leaving it out (``None``) when the answer has none."""
    return None if raw is None else [mapper(entry) for entry in raw]
