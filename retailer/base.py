"""
retailer/base.py — Abstract base class every retailer connector must implement.
"""
from abc import ABC, abstractmethod
from models import ProductResult, CartState, CartItem, PaymentMethod, OrderConfirmation


class BaseConnector(ABC):
    """Implement these 7 methods to add a new retailer."""

    @abstractmethod
    async def search_products(self, query: str, limit: int = 5) -> list[ProductResult]:
        """Search the retailer's catalog. Return top matches."""

    @abstractmethod
    async def get_product_details(self, product_id: str) -> ProductResult:
        """Fetch full details for a single product."""

    @abstractmethod
    async def add_to_cart(self, product_id: str, qty: int) -> CartItem:
        """Add a product to the session cart. Returns the new line item."""

    @abstractmethod
    async def get_cart(self) -> CartState:
        """Return the current cart with recalculated totals."""

    @abstractmethod
    async def update_cart_item(self, item_id: str, qty: int) -> CartState:
        """Change the qty of a line item. qty=0 removes it."""

    @abstractmethod
    async def get_payment_methods(self) -> list[PaymentMethod]:
        """Return saved payment methods for this user."""

    @abstractmethod
    async def place_order(self, payment_method_id: str) -> OrderConfirmation:
        """Place the order using the chosen payment method."""
