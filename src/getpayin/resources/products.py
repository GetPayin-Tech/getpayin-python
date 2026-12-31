"""Saved products: list, create, retrieve, update, delete and sales statistics."""

from __future__ import annotations

from typing import Any, Sequence

from .._record_wire import map_money, map_page, map_range, map_series
from .._records import RecordClient, RecordNames
from ..config import ResolvedConfig
from ..errors import GetpayinValidationError
from ..record_types import (
    DeleteResult,
    Page,
    Product,
    ProductsStats,
    ProductsStatsSeriesEntry,
    ProductStats,
    ProductStatsSeriesEntry,
    TopProductEntry,
    TopProducts,
)

__all__ = ["Products"]

_MAX_PRODUCT_PRICE = 999_999_999_999
_MAX_IMAGES = 8


class Products:
    """Your saved products: list, create, retrieve, update and delete them.

    Also read their sales statistics. Every call is signed with version 2 only,
    so the integration must send ``signature_v2``, which this SDK always does.

    A product that does not exist for your integration raises
    :class:`~getpayin.GetpayinNotFoundError`. A delete is refused with
    :class:`~getpayin.GetpayinConflictError` while a pay request or an estimate
    still uses the product. A rejected field, or an ``external_reference``
    another product already has, is a 422 :class:`~getpayin.GetpayinApiError`
    whose ``errors`` name the field.

    Charge a product by passing its ``id`` in the ``items`` of a payment.
    """

    def __init__(self, config: ResolvedConfig) -> None:
        self._records = RecordClient(config, RecordNames(collection="products", route="product"))

    def list(
        self,
        *,
        page: int | None = None,
        search: str | None = None,
        external_reference: str | None = None,
    ) -> Page[Product]:
        """List products, 20 to a page, oldest first (``GET /api/v2/integration/products``).

        ``meta`` carries the paging details. ``search`` is a partial match on the
        name; ``external_reference`` is an exact match.
        """
        return map_page(self._records.list(page, search, external_reference), _to_product)

    def create(
        self,
        *,
        name: str,
        price: int,
        currency: str,
        description: str | None = None,
        unit: str | None = None,
        images: Sequence[str] | None = None,
        external_reference: str | None = None,
        idempotency_key: str | None = None,
    ) -> Product:
        """Create a product (``POST /api/v2/integration/products``).

        ``price`` is an integer in hundredths of the major unit: ``12345`` is 123.45,
        and it is never converted. A float, a string or a boolean is refused. ``unit`` is
        the name of one of your units, in any case; an unknown one is refused.
        ``images`` is up to 8 HTTPS URLs. ``external_reference`` is your own id,
        unique among your products.

        Pass ``idempotency_key`` to make a retry of your own safe: the same key
        with the same request returns the first product, and with a different
        request it is refused with :class:`~getpayin.GetpayinIdempotencyKeyError`.
        Without one the SDK makes a key for the call and reuses it when it
        retries after a timeout or a 5xx.
        """
        _assert_price(price)
        _assert_images(images)

        fields = _write_fields(
            name=name,
            price=price,
            currency=currency,
            description=description,
            unit=unit,
            images=images,
            external_reference=external_reference,
        )

        return _to_product(self._records.create(fields, idempotency_key))

    def retrieve(self, product_id: str) -> Product:
        """Read one product (``GET /api/v2/integration/products/{id}``)."""
        return _to_product(self._records.retrieve(product_id))

    def update(
        self,
        product_id: str,
        *,
        name: str | None = None,
        price: int | None = None,
        currency: str | None = None,
        description: str | None = None,
        unit: str | None = None,
        images: Sequence[str] | None = None,
        external_reference: str | None = None,
    ) -> Product:
        """Change some fields of a product (``PATCH /api/v2/integration/products/{id}``).

        Send at least one; the others keep their values. Send ``description``,
        ``unit`` or ``external_reference`` as an empty string to clear it, and
        ``images=[]`` to clear the images; a list replaces the whole list. An
        update is never retried by the SDK.
        """
        fields = _write_fields(
            name=name,
            price=price,
            currency=currency,
            description=description,
            unit=unit,
            images=images,
            external_reference=external_reference,
        )

        if not fields:
            raise GetpayinValidationError(
                "Send at least one of name, price, currency, description, unit, images "
                "or external_reference.",
                "fields",
            )

        if price is not None:
            _assert_price(price)

        _assert_images(images)

        return _to_product(self._records.update(product_id, fields))

    def delete(self, product_id: str) -> DeleteResult:
        """Delete a product (``DELETE /api/v2/integration/products/{id}``).

        Refused with a 409 while a pay request or an estimate uses it.
        """
        data = self._records.remove(product_id)

        return DeleteResult(deleted=data.get("deleted") is True)

    def stats(
        self,
        *,
        from_: Any = None,
        to: Any = None,
        granularity: str | None = None,
    ) -> ProductsStats:
        """How many products you have and how many were added in the range.

        ``GET /api/v2/integration/products/stats``. ``from_`` and ``to`` are
        inclusive days (a ``YYYY-MM-DD`` string, a ``date``, or a ``datetime``
        read as its UTC day). With ``granularity`` (``day``, ``week`` or
        ``month``, which needs both days at most 366 days apart) the answer also
        has the number added in each period.
        """
        data = self._records.stats({"from_": from_, "to": to, "granularity": granularity})

        return ProductsStats(
            range=map_range(data["range"]),
            products=data["products"],
            added=data["added"],
            series=map_series(
                data.get("series"),
                lambda entry: ProductsStatsSeriesEntry(
                    period_start=entry["period_start"], added=entry["added"]
                ),
            ),
        )

    def retrieve_stats(
        self,
        product_id: str,
        *,
        from_: Any = None,
        to: Any = None,
        granularity: str | None = None,
    ) -> ProductStats:
        """The sales of one product over the range.

        ``GET /api/v2/integration/products/{id}/stats``: pay requests, quantity
        sold (which can have decimals), revenue per currency in minor units, and
        the first and last sale day.
        """
        data = self._records.stats_of(
            product_id, {"from_": from_, "to": to, "granularity": granularity}
        )

        return ProductStats(
            range=map_range(data["range"]),
            pay_requests=data["pay_requests"],
            quantity_sold=data["quantity_sold"],
            revenue=map_money(data.get("revenue")),
            first_sold_at=data.get("first_sold_at"),
            last_sold_at=data.get("last_sold_at"),
            series=map_series(
                data.get("series"),
                lambda entry: ProductStatsSeriesEntry(
                    period_start=entry["period_start"],
                    pay_requests=entry["pay_requests"],
                    quantity_sold=entry["quantity_sold"],
                    revenue=map_money(entry.get("revenue")),
                ),
            ),
        )

    def top(
        self,
        *,
        from_: Any = None,
        to: Any = None,
        limit: int | None = None,
    ) -> TopProducts:
        """Your best selling products over the range, most units first.

        ``GET /api/v2/integration/products/top``. ``limit`` is 1 to 10, default 10.
        """
        data = self._records.top(from_, to, limit)

        return TopProducts(
            range=map_range(data["range"]),
            limit=data["limit"],
            products=[
                TopProductEntry(
                    product=_to_product(entry["product"]),
                    quantity_sold=entry["quantity_sold"],
                    revenue=map_money(entry.get("revenue")),
                )
                for entry in data.get("products") or []
            ],
        )


def _write_fields(**fields: Any) -> dict[str, Any]:
    """The fields of a create or update, leaving out each one that was not given."""
    kept = {name: value for name, value in fields.items() if value is not None}

    if "images" in kept:
        kept["images"] = list(kept["images"])

    return kept


def _assert_price(price: Any) -> None:
    if (
        not isinstance(price, int)
        or isinstance(price, bool)
        or not 0 <= price <= _MAX_PRODUCT_PRICE
    ):
        raise GetpayinValidationError(
            "`price` must be a whole number of hundredths of the major unit from 0 to "
            f"{_MAX_PRODUCT_PRICE}; 12345 is 123.45.",
            "price",
        )


def _assert_images(images: Sequence[str] | None) -> None:
    if images is not None and len(images) > _MAX_IMAGES:
        raise GetpayinValidationError(f"A product carries at most {_MAX_IMAGES} images.", "images")


def _to_product(raw: Any) -> Product:
    return Product(
        id=raw["id"],
        name=raw["name"],
        description=raw.get("description"),
        price=raw["price"],
        currency=raw.get("currency"),
        unit=raw.get("unit"),
        images=list(raw.get("images") or []),
        external_reference=raw.get("external_reference"),
        created_at=raw.get("created_at"),
        updated_at=raw.get("updated_at"),
    )
