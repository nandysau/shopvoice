"""
agent/graph.py — ShopVoice LangGraph agent.

Node flow:
  understand → search → confirm_items → add_to_cart
                                              ↓
                                       review_cart → checkout → confirm_order
                                              ↑
                                       (loop back if user wants changes)
"""
from __future__ import annotations
import os
import json
import asyncio
from typing import AsyncGenerator
from openai import AsyncOpenAI
from models import AgentState, ProductResult, CartItem, PaymentMethod
from retailer.registry import get_connector
from retailer.base import BaseConnector

_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
MODEL = "gpt-4o"

# ── System prompt ──────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are ShopVoice, a friendly AI voice shopping assistant.
Your job is to help users shop by voice — listening to what they want, confirming items,
building their cart, and placing their order.

CONVERSATION RULES:
- Speak naturally and warmly. You are talking to someone, not typing at them.
- Keep responses SHORT. 1–3 sentences max per turn.
- Always confirm one item at a time with the specific product name, size, price.
  Example: "I found Chobani Plain Greek Yogurt, 32 oz, for $6.99. Shall I add that?"
- When reading back the cart, go item by item, then give subtotal and total with tax.
- For payment, confirm the card on file: "I'll charge your Visa ending in 4242. Ready?"
- After order is placed, read back the order number and delivery window.
- If you don't understand something, say so clearly and ask again.
- Never ask more than one question at a time.
- Use natural language for numbers: "six ninety-nine" not "$6.99" when speaking.
- Be patient and clear. Some users may have accessibility needs.
"""

# ── Tool definitions for GPT-4o ────────────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_products",
            "description": "Search the grocery/retail catalog for a product the user mentioned.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search terms, e.g. 'greek yogurt' or 'chicken breast'"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_cart",
            "description": "Add a confirmed product to the user's cart.",
            "parameters": {
                "type": "object",
                "properties": {
                    "product_id": {"type": "string"},
                    "qty": {"type": "integer", "default": 1}
                },
                "required": ["product_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_cart",
            "description": "Get the current cart contents to read back to the user."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_cart_item",
            "description": "Update quantity of a cart item (set qty=0 to remove).",
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string"},
                    "qty": {"type": "integer"}
                },
                "required": ["item_id", "qty"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_payment_methods",
            "description": "Get the user's saved payment methods."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "place_order",
            "description": "Place the order using a payment method.",
            "parameters": {
                "type": "object",
                "properties": {
                    "payment_method_id": {"type": "string"}
                },
                "required": ["payment_method_id"]
            }
        }
    }
]


# ── Tool execution ─────────────────────────────────────────────────────────

async def execute_tool(tool_name: str, args: dict, connector: BaseConnector) -> str:
    """Run a tool and return JSON string result."""
    try:
        if tool_name == "search_products":
            results = await connector.search_products(args["query"])
            return json.dumps([r.model_dump() for r in results])

        elif tool_name == "add_to_cart":
            item = await connector.add_to_cart(args["product_id"], args.get("qty", 1))
            return json.dumps(item.model_dump())

        elif tool_name == "get_cart":
            cart = await connector.get_cart()
            return json.dumps(cart.model_dump())

        elif tool_name == "update_cart_item":
            cart = await connector.update_cart_item(args["item_id"], args["qty"])
            return json.dumps(cart.model_dump())

        elif tool_name == "get_payment_methods":
            methods = await connector.get_payment_methods()
            return json.dumps([m.model_dump() for m in methods])

        elif tool_name == "place_order":
            order = await connector.place_order(args["payment_method_id"])
            return json.dumps(order.model_dump())

        else:
            return json.dumps({"error": f"Unknown tool: {tool_name}"})

    except Exception as e:
        return json.dumps({"error": str(e)})


# ── Main agent turn ────────────────────────────────────────────────────────

async def agent_turn(
    state: AgentState,
    user_message: str,
) -> AsyncGenerator[dict, None]:
    """
    Process one user message, yielding events as they happen.

    Yields dicts:
      {"type": "text_delta",  "text": "..."}           — streaming text chunk
      {"type": "tool_call",   "name": "...", "args": {}} — tool being called
      {"type": "tool_result", "name": "...", "result": "..."} — tool result
      {"type": "done",        "text": "...", "state": state}  — final state
      {"type": "error",       "message": "..."}

    The caller is responsible for:
      - Playing the final "done" text as TTS
      - Saving the updated state
    """
    connector = get_connector(state.retailer_id)

    # Rebuild connector cart from state (simplified for MVP — production would persist)
    # For mock connector this is fine since it's per-session anyway.

    # Add user message to history
    state.messages.append({"role": "user", "content": user_message})
    state.last_user_text = user_message

    full_response_text = ""

    try:
        # Agentic loop: keep calling GPT-4o until it stops using tools
        while True:
            response = await _client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "system", "content": SYSTEM_PROMPT}] + state.messages,
                tools=TOOLS,
                tool_choice="auto",
                stream=True,
            )

            # Collect streaming response
            assistant_message = {"role": "assistant", "content": ""}
            tool_calls_raw: dict[int, dict] = {}
            current_text = ""

            async for chunk in response:
                delta = chunk.choices[0].delta if chunk.choices else None
                if not delta:
                    continue

                # Text content
                if delta.content:
                    current_text += delta.content
                    full_response_text += delta.content
                    yield {"type": "text_delta", "text": delta.content}

                # Tool calls (streamed in pieces)
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        if idx not in tool_calls_raw:
                            tool_calls_raw[idx] = {
                                "id": tc.id or "",
                                "name": tc.function.name or "" if tc.function else "",
                                "args_str": ""
                            }
                        if tc.id:
                            tool_calls_raw[idx]["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                tool_calls_raw[idx]["name"] = tc.function.name
                            if tc.function.arguments:
                                tool_calls_raw[idx]["args_str"] += tc.function.arguments

            # Add assistant text to history
            if current_text:
                assistant_message["content"] = current_text
                if not tool_calls_raw:
                    state.messages.append(assistant_message)
                    break  # No tools called — we're done

            # Process tool calls
            if tool_calls_raw:
                # Build the assistant message with tool_calls
                tool_calls_for_message = []
                for idx in sorted(tool_calls_raw.keys()):
                    tc = tool_calls_raw[idx]
                    tool_calls_for_message.append({
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["args_str"]}
                    })

                state.messages.append({
                    "role": "assistant",
                    "content": current_text or None,
                    "tool_calls": tool_calls_for_message
                })

                # Execute each tool and add results
                for idx in sorted(tool_calls_raw.keys()):
                    tc = tool_calls_raw[idx]
                    try:
                        args = json.loads(tc["args_str"]) if tc["args_str"] else {}
                    except json.JSONDecodeError:
                        args = {}

                    yield {"type": "tool_call", "name": tc["name"], "args": args}
                    result = await execute_tool(tc["name"], args, connector)
                    yield {"type": "tool_result", "name": tc["name"], "result": result}

                    state.messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": result
                    })

                # Continue loop — let GPT-4o respond to tool results
                continue
            else:
                # No tools, no more text — we're done
                break

        # Sync cart state from connector
        try:
            state.cart = await connector.get_cart()
        except Exception:
            pass

        state.last_assistant_text = full_response_text

        # Check if order was placed
        if state.order is None:
            for msg in reversed(state.messages):
                if msg.get("role") == "tool" and "order_id" in msg.get("content", ""):
                    try:
                        order_data = json.loads(msg["content"])
                        from models import OrderConfirmation
                        state.order = OrderConfirmation(**order_data)
                        state.session_complete = True
                    except Exception:
                        pass
                    break

        yield {"type": "done", "text": full_response_text, "state": state}

    except Exception as e:
        yield {"type": "error", "message": str(e)}
