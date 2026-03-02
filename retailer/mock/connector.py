"""
retailer/mock/connector.py — Fully in-memory demo connector.
No external API calls. Great for pitches and local testing.
"""
import uuid
from datetime import datetime, timedelta
from retailer.base import BaseConnector
from models import ProductResult, CartState, CartItem, PaymentMethod, OrderConfirmation

# ── Fake product catalog ──────────────────────────────────────────────────

CATALOG: list[ProductResult] = [
    ProductResult(product_id="p001", name="Organic Whole Milk", brand="Horizon", size="1 gallon", price=5.99),
    ProductResult(product_id="p002", name="2% Reduced Fat Milk", brand="Organic Valley", size="1 gallon", price=5.49),
    ProductResult(product_id="p003", name="Almond Milk Unsweetened", brand="Califia Farms", size="48 oz", price=4.99),
    ProductResult(product_id="p004", name="Chicken Breast Boneless Skinless", brand="Perdue", size="2 lb pack", price=8.99),
    ProductResult(product_id="p005", name="Ground Beef 80/20", brand="store brand", size="1 lb", price=5.49),
    ProductResult(product_id="p006", name="Broccoli Florets", brand="store brand", size="12 oz bag", price=2.99),
    ProductResult(product_id="p007", name="Baby Spinach", brand="Earthbound Farm", size="5 oz", price=3.49),
    ProductResult(product_id="p008", name="Greek Yogurt Plain", brand="Chobani", size="32 oz", price=6.99),
    ProductResult(product_id="p009", name="Greek Yogurt Vanilla", brand="Chobani", size="32 oz", price=7.49),
    ProductResult(product_id="p010", name="Coffee Medium Roast Ground", brand="Folgers", size="30.5 oz", price=9.99),
    ProductResult(product_id="p011", name="Coffee Dark Roast Whole Bean", brand="Starbucks", size="12 oz", price=11.99),
    ProductResult(product_id="p012", name="Pasta Penne", brand="Barilla", size="16 oz", price=1.99),
    ProductResult(product_id="p013", name="Pasta Spaghetti", brand="Barilla", size="16 oz", price=1.99),
    ProductResult(product_id="p014", name="Tomato Sauce Marinara", brand="Rao's", size="24 oz jar", price=8.99),
    ProductResult(product_id="p015", name="Tomato Sauce Classic", brand="Prego", size="24 oz jar", price=3.49),
    ProductResult(product_id="p016", name="Sourdough Bread", brand="Dave's Killer Bread", size="27 oz loaf", price=6.49),
    ProductResult(product_id="p017", name="White Sandwich Bread", brand="Wonder", size="20 oz", price=3.99),
    ProductResult(product_id="p018", name="Eggs Large Grade A", brand="store brand", size="1 dozen", price=3.99),
    ProductResult(product_id="p019", name="Cheddar Cheese Sharp", brand="Tillamook", size="16 oz block", price=6.99),
    ProductResult(product_id="p020", name="Orange Juice No Pulp", brand="Tropicana", size="52 oz", price=5.49),
]

PAYMENT_METHODS = [
    PaymentMethod(method_id="pay001", label="Visa ending in 4242", is_default=True),
    PaymentMethod(method_id="pay002", label="Mastercard ending in 8888"),
]


class MockConnector(BaseConnector):
    """Simple in-memory connector. Cart state lives in this instance."""

    def __init__(self):
        self._cart_items: dict[str, CartItem] = {}   # item_id → CartItem

    # ── keyword search ──────────────────────────────────────────────────
    async def search_products(self, query: str, limit: int = 5) -> list[ProductResult]:
        q = query.lower()
        scored: list[tuple[int, ProductResult]] = []
        for p in CATALOG:
            text = f"{p.name} {p.brand or ''} {p.size or ''}".lower()
            score = sum(word in text for word in q.split())
            if score > 0:
                scored.append((score, p))
        scored.sort(key=lambda x: -x[0])
        return [p for _, p in scored[:limit]]

    async def get_product_details(self, product_id: str) -> ProductResult:
        for p in CATALOG:
            if p.product_id == product_id:
                return p
        raise ValueError(f"Product {product_id} not found")

    async def add_to_cart(self, product_id: str, qty: int) -> CartItem:
        product = await self.get_product_details(product_id)
        # check if already in cart
        for item in self._cart_items.values():
            if item.product_id == product_id:
                item.qty += qty
                item.line_total = round(item.unit_price * item.qty, 2)
                return item
        item_id = f"cart_{uuid.uuid4().hex[:8]}"
        item = CartItem(
            item_id=item_id,
            product_id=product_id,
            name=product.name,
            qty=qty,
            unit_price=product.price,
        )
        self._cart_items[item_id] = item
        return item

    async def get_cart(self) -> CartState:
        state = CartState(items=list(self._cart_items.values()))
        return state.recalculate()

    async def update_cart_item(self, item_id: str, qty: int) -> CartState:
        if qty <= 0:
            self._cart_items.pop(item_id, None)
        elif item_id in self._cart_items:
            self._cart_items[item_id].qty = qty
            self._cart_items[item_id].line_total = round(
                self._cart_items[item_id].unit_price * qty, 2
            )
        return await self.get_cart()

    async def get_payment_methods(self) -> list[PaymentMethod]:
        return PAYMENT_METHODS

    async def place_order(self, payment_method_id: str) -> OrderConfirmation:
        cart = await self.get_cart()
        delivery = datetime.now() + timedelta(days=1)
        return OrderConfirmation(
            order_id=f"ORD-{uuid.uuid4().hex[:8].upper()}",
            total=cart.total,
            delivery_estimate=delivery.strftime("%A, %b %-d between 2–6 PM"),
            items_summary=f"{len(cart.items)} item{'s' if len(cart.items) != 1 else ''}",
        )
