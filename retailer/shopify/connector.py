"""
retailer/shopify/connector.py — Real Shopify Storefront + Admin API connector.

Requires:
  SHOPIFY_STORE_URL         = https://your-store.myshopify.com
  SHOPIFY_STOREFRONT_TOKEN  = your Storefront API token (public)
  SHOPIFY_ADMIN_TOKEN       = your Admin API token (private – server-side only)

Storefront API docs: https://shopify.dev/docs/api/storefront
Admin API docs:      https://shopify.dev/docs/api/admin-rest
"""
import os
import uuid
import httpx
from datetime import datetime, timedelta
from retailer.base import BaseConnector
from models import ProductResult, CartState, CartItem, PaymentMethod, OrderConfirmation


STOREFRONT_URL = lambda: f"{os.getenv('SHOPIFY_STORE_URL')}/api/2024-01/graphql.json"
ADMIN_URL      = lambda: f"{os.getenv('SHOPIFY_STORE_URL')}/admin/api/2024-01"
SF_HEADERS     = lambda: {
    "Content-Type": "application/json",
    "X-Shopify-Storefront-Access-Token": os.getenv("SHOPIFY_STOREFRONT_TOKEN", ""),
}
ADMIN_HEADERS  = lambda: {
    "Content-Type": "application/json",
    "X-Shopify-Access-Token": os.getenv("SHOPIFY_ADMIN_TOKEN", ""),
}


class ShopifyConnector(BaseConnector):
    """
    Connects ShopVoice to a Shopify store.

    Cart state is tracked via Shopify's Storefront cart API (cart ID stored in-memory
    per session — swap to Redis/DB for production).
    """

    def __init__(self):
        self._cart_id: str | None = None      # Shopify cart GID
        self._cart_items_cache: dict = {}     # item_id → CartItem

    # ── Search ──────────────────────────────────────────────────────────
    async def search_products(self, query: str, limit: int = 5) -> list[ProductResult]:
        gql = """
        query SearchProducts($query: String!, $limit: Int!) {
          products(first: $limit, query: $query) {
            edges {
              node {
                id
                title
                vendor
                description
                featuredImage { url }
                priceRange { minVariantPrice { amount } }
                variants(first: 1) {
                  edges { node { id availableForSale } }
                }
              }
            }
          }
        }
        """
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                STOREFRONT_URL(),
                headers=SF_HEADERS(),
                json={"query": gql, "variables": {"query": query, "limit": limit}},
            )
            resp.raise_for_status()
            data = resp.json()

        results = []
        for edge in data["data"]["products"]["edges"]:
            n = edge["node"]
            variant = n["variants"]["edges"][0]["node"] if n["variants"]["edges"] else {}
            results.append(ProductResult(
                product_id=n["id"],
                name=n["title"],
                brand=n.get("vendor"),
                description=(n.get("description") or "")[:200],
                price=float(n["priceRange"]["minVariantPrice"]["amount"]),
                image_url=(n["featuredImage"] or {}).get("url"),
                in_stock=variant.get("availableForSale", True),
            ))
        return results

    async def get_product_details(self, product_id: str) -> ProductResult:
        results = await self.search_products(f"id:{product_id}", limit=1)
        if not results:
            raise ValueError(f"Product {product_id} not found")
        return results[0]

    # ── Cart ─────────────────────────────────────────────────────────────
    async def _ensure_cart(self):
        if self._cart_id:
            return
        gql = """
        mutation CartCreate {
          cartCreate { cart { id } }
        }
        """
        async with httpx.AsyncClient() as client:
            resp = await client.post(STOREFRONT_URL(), headers=SF_HEADERS(), json={"query": gql})
            resp.raise_for_status()
            self._cart_id = resp.json()["data"]["cartCreate"]["cart"]["id"]

    async def add_to_cart(self, product_id: str, qty: int) -> CartItem:
        await self._ensure_cart()
        # product_id here is the Shopify variant GID (or product GID — fetch variant first)
        product = await self.get_product_details(product_id)
        gql = """
        mutation AddLines($cartId: ID!, $lines: [CartLineInput!]!) {
          cartLinesAdd(cartId: $cartId, lines: $lines) {
            cart { id lines(first: 50) { edges { node { id quantity merchandise { ... on ProductVariant { id product { title } price { amount } } } } } } }
          }
        }
        """
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                STOREFRONT_URL(),
                headers=SF_HEADERS(),
                json={"query": gql, "variables": {
                    "cartId": self._cart_id,
                    "lines": [{"merchandiseId": product_id, "quantity": qty}],
                }},
            )
            resp.raise_for_status()
            lines = resp.json()["data"]["cartLinesAdd"]["cart"]["lines"]["edges"]

        for edge in lines:
            n = edge["node"]
            merch = n["merchandise"]
            item = CartItem(
                item_id=n["id"],
                product_id=merch["id"],
                name=merch["product"]["title"],
                qty=n["quantity"],
                unit_price=float(merch["price"]["amount"]),
            )
            self._cart_items_cache[item.item_id] = item
            if merch["product"]["title"] == product.name:
                return item
        raise RuntimeError("Cart line not found after add")

    async def get_cart(self) -> CartState:
        if not self._cart_id:
            return CartState()
        gql = """
        query GetCart($cartId: ID!) {
          cart(id: $cartId) {
            lines(first: 50) {
              edges { node { id quantity merchandise { ... on ProductVariant { id product { title } price { amount } } } } }
            }
            cost { subtotalAmount { amount } totalTaxAmount { amount } totalAmount { amount } }
          }
        }
        """
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                STOREFRONT_URL(), headers=SF_HEADERS(),
                json={"query": gql, "variables": {"cartId": self._cart_id}},
            )
            resp.raise_for_status()
            cart_data = resp.json()["data"]["cart"]

        items = []
        for edge in cart_data["lines"]["edges"]:
            n = edge["node"]
            m = n["merchandise"]
            items.append(CartItem(
                item_id=n["id"],
                product_id=m["id"],
                name=m["product"]["title"],
                qty=n["quantity"],
                unit_price=float(m["price"]["amount"]),
            ))
        cost = cart_data["cost"]
        state = CartState(
            items=items,
            subtotal=float(cost["subtotalAmount"]["amount"]),
            tax=float((cost.get("totalTaxAmount") or {}).get("amount", 0)),
            total=float(cost["totalAmount"]["amount"]),
        )
        return state

    async def update_cart_item(self, item_id: str, qty: int) -> CartState:
        await self._ensure_cart()
        if qty <= 0:
            gql = "mutation Remove($cartId: ID!, $lineIds: [ID!]!) { cartLinesRemove(cartId: $cartId, lineIds: $lineIds) { cart { id } } }"
            variables = {"cartId": self._cart_id, "lineIds": [item_id]}
        else:
            gql = "mutation Update($cartId: ID!, $lines: [CartLineUpdateInput!]!) { cartLinesUpdate(cartId: $cartId, lines: $lines) { cart { id } } }"
            variables = {"cartId": self._cart_id, "lines": [{"id": item_id, "quantity": qty}]}

        async with httpx.AsyncClient() as client:
            resp = await client.post(STOREFRONT_URL(), headers=SF_HEADERS(), json={"query": gql, "variables": variables})
            resp.raise_for_status()
        return await self.get_cart()

    # ── Payment & Orders ─────────────────────────────────────────────────
    async def get_payment_methods(self) -> list[PaymentMethod]:
        # Shopify Storefront doesn't expose saved cards directly.
        # For MVP, return a placeholder — in production, integrate with
        # Shopify's customer payment methods via the Customer API.
        return [PaymentMethod(method_id="shopify_default", label="Saved card on file", is_default=True)]

    async def place_order(self, payment_method_id: str) -> OrderConfirmation:
        # Shopify checkout is handled client-side via Storefront checkout URL.
        # For server-side MVP demo, we simulate an order via Admin API draft orders.
        cart = await self.get_cart()
        line_items = [{"variant_id": item.product_id.split("/")[-1], "quantity": item.qty} for item in cart.items]

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{ADMIN_URL()}/draft_orders.json",
                headers=ADMIN_HEADERS(),
                json={"draft_order": {"line_items": line_items}},
            )
            resp.raise_for_status()
            draft = resp.json()["draft_order"]

        delivery = datetime.now() + timedelta(days=1)
        return OrderConfirmation(
            order_id=str(draft["id"]),
            total=float(draft["total_price"]),
            delivery_estimate=delivery.strftime("%A, %b %-d between 2–6 PM"),
            items_summary=f"{len(cart.items)} items",
        )
