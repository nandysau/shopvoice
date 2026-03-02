"""
tests/test_agent.py — Integration tests for the ShopVoice agent.
Run with: pytest tests/ -v

Requires:
  OPENAI_API_KEY set in .env
  (Uses mock connector, no real retailer API needed)
"""
import asyncio
import pytest
import os
from dotenv import load_dotenv

load_dotenv()

# Must import after dotenv
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from models import AgentState
from agent.graph import agent_turn
from retailer.mock.connector import MockConnector


def make_state():
    return AgentState(session_id="test-123", retailer_id="mock")


async def run_turn(state: AgentState, user_text: str) -> tuple[str, AgentState]:
    """Run one agent turn, collect full response text."""
    full_text = ""
    final_state = state
    async for event in agent_turn(state, user_text):
        if event["type"] == "text_delta":
            full_text += event["text"]
        elif event["type"] == "done":
            full_text = event.get("text", full_text)
            final_state = event["state"]
    return full_text, final_state


# ── Mock connector tests (no OpenAI needed) ───────────────────────────────

class TestMockConnector:
    @pytest.mark.asyncio
    async def test_search_milk(self):
        conn = MockConnector()
        results = await conn.search_products("milk")
        assert len(results) > 0
        assert any("milk" in r.name.lower() for r in results)

    @pytest.mark.asyncio
    async def test_add_to_cart(self):
        conn = MockConnector()
        item = await conn.add_to_cart("p001", 2)
        assert item.qty == 2
        assert item.unit_price > 0

    @pytest.mark.asyncio
    async def test_cart_totals(self):
        conn = MockConnector()
        await conn.add_to_cart("p001", 1)   # $5.99
        await conn.add_to_cart("p004", 1)   # $8.99
        cart = await conn.get_cart()
        assert cart.subtotal == pytest.approx(14.98)
        assert cart.total > cart.subtotal   # tax added

    @pytest.mark.asyncio
    async def test_update_remove_item(self):
        conn = MockConnector()
        item = await conn.add_to_cart("p001", 1)
        cart = await conn.update_cart_item(item.item_id, 0)
        assert len(cart.items) == 0

    @pytest.mark.asyncio
    async def test_place_order(self):
        conn = MockConnector()
        await conn.add_to_cart("p001", 1)
        methods = await conn.get_payment_methods()
        order = await conn.place_order(methods[0].method_id)
        assert order.order_id.startswith("ORD-")
        assert order.total > 0


# ── Agent tests (requires OPENAI_API_KEY) ─────────────────────────────────

@pytest.mark.skipif(not os.getenv("OPENAI_API_KEY"), reason="No OPENAI_API_KEY set")
class TestAgent:
    @pytest.mark.asyncio
    async def test_greeting_response(self):
        state = make_state()
        text, state = await run_turn(state, "Hi, I want to buy some groceries")
        assert len(text) > 10
        assert state.last_assistant_text == text

    @pytest.mark.asyncio
    async def test_add_item_flow(self):
        state = make_state()
        text, state = await run_turn(state, "Add some milk please")
        assert len(text) > 0
        # Agent should have searched and responded about milk

    @pytest.mark.asyncio
    async def test_multi_item_request(self):
        state = make_state()
        text, state = await run_turn(state, "I need milk, chicken, and broccoli")
        assert len(text) > 0

    @pytest.mark.asyncio
    async def test_full_checkout_flow(self):
        """Simulate an end-to-end shopping session."""
        state = make_state()

        # Add item
        _, state = await run_turn(state, "Add one gallon of whole milk")

        # Confirm (simulate user saying yes)
        _, state = await run_turn(state, "Yes")

        # Check cart
        _, state = await run_turn(state, "What's in my cart?")

        # Start checkout
        _, state = await run_turn(state, "I'm ready to pay")

        # This should prompt for payment confirmation
        assert len(state.messages) > 4


if __name__ == "__main__":
    # Quick smoke test without pytest
    async def smoke_test():
        print("Testing mock connector...")
        conn = MockConnector()
        results = await conn.search_products("yogurt")
        print(f"  Search 'yogurt': {len(results)} results")
        for r in results[:2]:
            print(f"    - {r.name} ${r.price}")

        item = await conn.add_to_cart(results[0].product_id, 2)
        print(f"  Added to cart: {item.name} x{item.qty}")

        cart = await conn.get_cart()
        print(f"  Cart total: ${cart.total:.2f}")

        methods = await conn.get_payment_methods()
        order = await conn.place_order(methods[0].method_id)
        print(f"  Order placed: {order.order_id}")
        print("\n✅ Mock connector OK")

        if os.getenv("OPENAI_API_KEY"):
            print("\nTesting agent (1 turn)...")
            state = make_state()
            text, state = await run_turn(state, "I'd like to buy some coffee")
            print(f"  Agent response: {text[:100]}...")
            print("✅ Agent OK")
        else:
            print("\n⚠️  Skipping agent test (no OPENAI_API_KEY)")

    asyncio.run(smoke_test())
