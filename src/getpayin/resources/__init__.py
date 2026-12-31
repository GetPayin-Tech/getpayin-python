"""Resource namespaces exposed on :class:`~getpayin.client.GetpayinClient`."""

from .cards import Cards
from .customers import Customers
from .invoices import Invoices
from .payments import Payments
from .products import Products
from .recurring import Recurring
from .vcc import Vcc

__all__ = ["Invoices", "Payments", "Vcc", "Cards", "Recurring", "Products", "Customers"]
