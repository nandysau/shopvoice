"""
models.py — Shared Pydantic data models for ShopVoice.
All layers (agent, retailer connectors, API) use these.
"""
from __future__ import annotations
from typing import Optional
from pydantic import BaseModel, Field


class ProductResult(BaseModel):
    """A product returned from a catalog search."""
    product_id: str
    name: str
    brand: Optional[str] = None
    size: Optional[str] = None          # e.g. "32 oz", "6-pack"
    price: float                         # unit price in USD
    image_url: Optional[str] = None
    in_stock: bool = True
    description: Optional[str] = None


class CartItem(BaseModel):
    """One line in the cart."""
    item_id: str                         # retailer-side cart line ID
    product_id: str
    name: str
    qty: int
    unit_price: float
    line_total: float = Field(default=0.0)

    def model_post_init(self, __context):
        self.line_total = round(self.unit_price * self.qty, 2)


class CartState(BaseModel):
    """Full state of the user's cart."""
    items: list[CartItem] = []
    subtotal: float = 0.0
    tax: float = 0.0
    total: float = 0.0

    def recalculate(self):
        self.subtotal = round(sum(i.line_total for i in self.items), 2)
        self.tax = round(self.subtotal * 0.08, 2)   # 8% flat for MVP
        self.total = round(self.subtotal + self.tax, 2)
        return self


class PaymentMethod(BaseModel):
    method_id: str
    label: str          # e.g. "Visa ending in 4242"
    is_default: bool = False


class OrderConfirmation(BaseModel):
    order_id: str
    total: float
    delivery_estimate: str   # human-readable, e.g. "Tomorrow, 2–6 PM"
    items_summary: str        # e.g. "3 items"


# ── Agent state ──────────────────────────────────────────────────────────

class AgentState(BaseModel):
    """Mutable state passed between LangGraph nodes."""
    session_id: str
    retailer_id: str

    # conversation
    messages: list[dict] = []           # OpenAI message dicts
    last_user_text: str = ""
    last_assistant_text: str = ""

    # shopping context
    pending_items: list[str] = []       # items mentioned but not confirmed
    search_results: list[ProductResult] = []
    cart: CartState = Field(default_factory=CartState)
    payment_methods: list[PaymentMethod] = []
    chosen_payment_id: Optional[str] = None
    order: Optional[OrderConfirmation] = None

    # flow control
    current_node: str = "listen"
    awaiting_user_input: bool = False
    session_complete: bool = False
    error: Optional[str] = None

    class Config:
        arbitrary_types_allowed = True
