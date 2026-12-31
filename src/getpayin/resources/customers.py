"""Saved customers: list, create, retrieve, update, delete and payment statistics."""

from __future__ import annotations

from typing import Any

from .._record_wire import map_money, map_page, map_range, map_series
from .._records import RecordClient, RecordNames
from ..config import ResolvedConfig
from ..errors import GetpayinValidationError
from ..record_types import (
    Customer,
    CustomersStats,
    CustomersStatsSeriesEntry,
    CustomerStats,
    CustomerStatsSeriesEntry,
    DeleteResult,
    Page,
    TopCustomerEntry,
    TopCustomers,
)

__all__ = ["Customers"]


class Customers:
    """Your saved customers: list, create, retrieve, update and delete them.

    Also read their payment statistics. Every call is signed with version 2 only,
    so the integration must send ``signature_v2``, which this SDK always does.

    A customer that does not exist for your integration raises
    :class:`~getpayin.GetpayinNotFoundError`. A delete is refused with
    :class:`~getpayin.GetpayinConflictError` while the customer has pay requests.
    A rejected field, an email another customer already has (deleted customers
    count), or an ``external_reference`` another customer already has, is a 422
    :class:`~getpayin.GetpayinApiError` whose ``errors`` name the field.

    Start a payment for a customer by passing its ``id`` as ``customer_id`` to
    ``invoices.create``.
    """

    def __init__(self, config: ResolvedConfig) -> None:
        self._records = RecordClient(config, RecordNames(collection="customers", route="customer"))

    def list(
        self,
        *,
        page: int | None = None,
        search: str | None = None,
        external_reference: str | None = None,
    ) -> Page[Customer]:
        """List customers, 20 to a page, oldest first (``GET /api/v2/integration/customers``).

        ``meta`` carries the paging details. ``search`` is a partial match on the
        display name, email or phone; ``external_reference`` is an exact match.
        """
        return map_page(self._records.list(page, search, external_reference), _to_customer)

    def create(
        self,
        *,
        first_name: str,
        last_name: str,
        display_name: str | None = None,
        contact_name: str | None = None,
        email: str | None = None,
        phone: str | None = None,
        website: str | None = None,
        vat_number: str | None = None,
        currency: str | None = None,
        external_reference: str | None = None,
        idempotency_key: str | None = None,
    ) -> Customer:
        """Create a customer (``POST /api/v2/integration/customers``).

        ``first_name`` and ``last_name`` hold letters and spaces only, 95
        characters at most. ``display_name`` defaults to the two names. ``email``
        may belong to one customer of yours, deleted customers included.
        ``currency`` defaults to your account currency. ``external_reference`` is
        your own id, unique among your customers.

        Pass ``idempotency_key`` to make a retry of your own safe: the same key
        with the same request returns the first customer, and with a different
        request it is refused with :class:`~getpayin.GetpayinIdempotencyKeyError`.
        Without one the SDK makes a key for the call and reuses it when it
        retries after a timeout or a 5xx.
        """
        fields = _write_fields(
            display_name=display_name,
            first_name=first_name,
            last_name=last_name,
            contact_name=contact_name,
            email=email,
            phone=phone,
            website=website,
            vat_number=vat_number,
            currency=currency,
            external_reference=external_reference,
        )

        return _to_customer(self._records.create(fields, idempotency_key))

    def retrieve(self, customer_id: str) -> Customer:
        """Read one customer (``GET /api/v2/integration/customers/{id}``)."""
        return _to_customer(self._records.retrieve(customer_id))

    def update(
        self,
        customer_id: str,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        display_name: str | None = None,
        contact_name: str | None = None,
        email: str | None = None,
        phone: str | None = None,
        website: str | None = None,
        vat_number: str | None = None,
        currency: str | None = None,
        external_reference: str | None = None,
    ) -> Customer:
        """Change some fields of a customer (``PATCH /api/v2/integration/customers/{id}``).

        Send at least one; the others keep their values. Send an optional field
        as an empty string to clear it; an empty ``display_name`` or ``currency``
        is ignored. An update is never retried by the SDK.
        """
        fields = _write_fields(
            display_name=display_name,
            first_name=first_name,
            last_name=last_name,
            contact_name=contact_name,
            email=email,
            phone=phone,
            website=website,
            vat_number=vat_number,
            currency=currency,
            external_reference=external_reference,
        )

        if not fields:
            raise GetpayinValidationError(
                "Send at least one of display_name, first_name, last_name, contact_name, email, "
                "phone, website, vat_number, currency or external_reference.",
                "fields",
            )

        return _to_customer(self._records.update(customer_id, fields))

    def delete(self, customer_id: str) -> DeleteResult:
        """Delete a customer (``DELETE /api/v2/integration/customers/{id}``).

        Refused with a 409 while the customer has pay requests.
        """
        data = self._records.remove(customer_id)

        return DeleteResult(deleted=data.get("deleted") is True)

    def stats(
        self,
        *,
        from_: Any = None,
        to: Any = None,
        granularity: str | None = None,
    ) -> CustomersStats:
        """How many customers you have, how many were added in the range and how many paid.

        ``GET /api/v2/integration/customers/stats``. With ``granularity`` the
        answer also has the same figures for each period.
        """
        data = self._records.stats({"from_": from_, "to": to, "granularity": granularity})

        return CustomersStats(
            range=map_range(data["range"]),
            customers=data["customers"],
            added=data["added"],
            paying=data["paying"],
            series=map_series(
                data.get("series"),
                lambda entry: CustomersStatsSeriesEntry(
                    period_start=entry["period_start"],
                    added=entry["added"],
                    paying=entry["paying"],
                ),
            ),
        )

    def retrieve_stats(
        self,
        customer_id: str,
        *,
        from_: Any = None,
        to: Any = None,
        granularity: str | None = None,
    ) -> CustomerStats:
        """The payments of one customer over the range.

        ``GET /api/v2/integration/customers/{id}/stats``: how many, what was paid
        and refunded per currency in minor units, the last payment day and the
        pay requests still open.
        """
        data = self._records.stats_of(
            customer_id, {"from_": from_, "to": to, "granularity": granularity}
        )

        return CustomerStats(
            range=map_range(data["range"]),
            payments_count=data["payments_count"],
            paid=map_money(data.get("paid")),
            refunded=map_money(data.get("refunded")),
            last_payment_at=data.get("last_payment_at"),
            open_pay_requests=data["open_pay_requests"],
            series=map_series(
                data.get("series"),
                lambda entry: CustomerStatsSeriesEntry(
                    period_start=entry["period_start"],
                    payments_count=entry["payments_count"],
                    paid=map_money(entry.get("paid")),
                    refunded=map_money(entry.get("refunded")),
                ),
            ),
        )

    def top(
        self,
        *,
        from_: Any = None,
        to: Any = None,
        limit: int | None = None,
    ) -> TopCustomers:
        """Your customers with the most received payments over the range.

        ``GET /api/v2/integration/customers/top``. ``limit`` is 1 to 10, default 10.
        """
        data = self._records.top(from_, to, limit)

        return TopCustomers(
            range=map_range(data["range"]),
            limit=data["limit"],
            customers=[
                TopCustomerEntry(
                    customer=_to_customer(entry["customer"]),
                    payments_count=entry["payments_count"],
                    paid=map_money(entry.get("paid")),
                )
                for entry in data.get("customers") or []
            ],
        )


def _write_fields(**fields: Any) -> dict[str, Any]:
    """The fields of a create or update, leaving out each one that was not given."""
    return {name: value for name, value in fields.items() if value is not None}


def _to_customer(raw: Any) -> Customer:
    return Customer(
        id=raw["id"],
        display_name=raw.get("display_name"),
        first_name=raw.get("first_name"),
        last_name=raw.get("last_name"),
        contact_name=raw.get("contact_name"),
        email=raw.get("email"),
        phone=raw.get("phone"),
        website=raw.get("website"),
        vat_number=raw.get("vat_number"),
        currency=raw.get("currency"),
        external_reference=raw.get("external_reference"),
        created_at=raw.get("created_at"),
        updated_at=raw.get("updated_at"),
    )
