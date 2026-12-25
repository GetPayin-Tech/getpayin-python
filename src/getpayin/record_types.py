"""Result types of the products and customers resources.

Money is always an integer in minor units, so ``12345`` is 123.45, and it is
never summed across currencies: an amount comes with its currency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, TypeVar

__all__ = [
    "PageMeta",
    "Page",
    "Money",
    "StatsRange",
    "DeleteResult",
    "Product",
    "ProductsStatsSeriesEntry",
    "ProductsStats",
    "ProductStatsSeriesEntry",
    "ProductStats",
    "TopProductEntry",
    "TopProducts",
    "Customer",
    "CustomersStatsSeriesEntry",
    "CustomersStats",
    "CustomerStatsSeriesEntry",
    "CustomerStats",
    "TopCustomerEntry",
    "TopCustomers",
]

T = TypeVar("T")


@dataclass(frozen=True)
class PageMeta:
    """The paging details of a list answer."""

    current_page: int
    last_page: int
    per_page: int
    total: int


@dataclass(frozen=True)
class Page(Generic[T]):
    """One page of records, with the paging details."""

    data: list[T]
    meta: PageMeta


@dataclass(frozen=True)
class Money:
    """An amount in one currency, in minor units, so ``12345`` is 123.45."""

    currency: str
    amount: int


@dataclass(frozen=True)
class StatsRange:
    """The range a statistics answer covers; ``from_`` and ``to`` are None when not sent."""

    timezone: str
    from_: str | None = None
    to: str | None = None


@dataclass(frozen=True)
class DeleteResult:
    deleted: bool


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    price: int
    description: str | None = None
    currency: str | None = None
    unit: str | None = None
    images: list[str] = field(default_factory=list)
    external_reference: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class ProductsStatsSeriesEntry:
    period_start: str
    added: int


@dataclass(frozen=True)
class ProductsStats:
    range: StatsRange
    products: int
    added: int
    series: list[ProductsStatsSeriesEntry] | None = None


@dataclass(frozen=True)
class ProductStatsSeriesEntry:
    period_start: str
    pay_requests: int
    quantity_sold: float
    revenue: list[Money]


@dataclass(frozen=True)
class ProductStats:
    range: StatsRange
    pay_requests: int
    quantity_sold: float
    revenue: list[Money]
    first_sold_at: str | None = None
    last_sold_at: str | None = None
    series: list[ProductStatsSeriesEntry] | None = None


@dataclass(frozen=True)
class TopProductEntry:
    product: Product
    quantity_sold: float
    revenue: list[Money]


@dataclass(frozen=True)
class TopProducts:
    range: StatsRange
    limit: int
    products: list[TopProductEntry]


@dataclass(frozen=True)
class Customer:
    id: str
    display_name: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    contact_name: str | None = None
    email: str | None = None
    phone: str | None = None
    website: str | None = None
    vat_number: str | None = None
    currency: str | None = None
    external_reference: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class CustomersStatsSeriesEntry:
    period_start: str
    added: int
    paying: int


@dataclass(frozen=True)
class CustomersStats:
    range: StatsRange
    customers: int
    added: int
    paying: int
    series: list[CustomersStatsSeriesEntry] | None = None


@dataclass(frozen=True)
class CustomerStatsSeriesEntry:
    period_start: str
    payments_count: int
    paid: list[Money]
    refunded: list[Money]


@dataclass(frozen=True)
class CustomerStats:
    range: StatsRange
    payments_count: int
    paid: list[Money]
    refunded: list[Money]
    open_pay_requests: int
    last_payment_at: str | None = None
    series: list[CustomerStatsSeriesEntry] | None = None


@dataclass(frozen=True)
class TopCustomerEntry:
    customer: Customer
    payments_count: int
    paid: list[Money]


@dataclass(frozen=True)
class TopCustomers:
    range: StatsRange
    limit: int
    customers: list[TopCustomerEntry]
