"""
frontend/app.py — ShopVoice Streamlit demo UI.

Run with:
  streamlit run frontend/app.py

Make sure the FastAPI backend is running first:
  uvicorn api.main:app --reload --port 8000
"""
import streamlit as st
import requests
import json
import base64
import time
from audio_recorder_streamlit import audio_recorder   # pip install audio-recorder-streamlit

API_URL = "http://localhost:8000"

# ── Page config ────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="ShopVoice",
    page_icon="🛒",
    layout="wide",
)

# ── Custom CSS ─────────────────────────────────────────────────────────────
st.markdown("""
<style>
  .main { background-color: #f8f9fa; }
  .chat-bubble-user {
    background: #0066cc; color: white; border-radius: 18px 18px 4px 18px;
    padding: 10px 16px; margin: 6px 0; display: inline-block;
    max-width: 80%; float: right; clear: both;
  }
  .chat-bubble-assistant {
    background: white; color: #333; border-radius: 18px 18px 18px 4px;
    padding: 10px 16px; margin: 6px 0; display: inline-block;
    max-width: 80%; float: left; clear: both; box-shadow: 0 1px 3px rgba(0,0,0,0.1);
  }
  .cart-item { background: white; border-radius: 8px; padding: 8px 12px; margin: 4px 0;
               box-shadow: 0 1px 2px rgba(0,0,0,0.08); }
  .total-row { font-size: 1.1em; font-weight: bold; border-top: 2px solid #eee; padding-top: 8px; }
</style>
""", unsafe_allow_html=True)


# ── Session state init ─────────────────────────────────────────────────────
def init_session():
    if "shopvoice_session_id" not in st.session_state:
        st.session_state.shopvoice_session_id = None
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "cart" not in st.session_state:
        st.session_state.cart = {"items": [], "subtotal": 0, "tax": 0, "total": 0}
    if "session_complete" not in st.session_state:
        st.session_state.session_complete = False
    if "order" not in st.session_state:
        st.session_state.order = None

init_session()


# ── API helpers ────────────────────────────────────────────────────────────
def start_session(retailer_id: str = "mock"):
    resp = requests.post(f"{API_URL}/sessions", json={"retailer_id": retailer_id})
    resp.raise_for_status()
    data = resp.json()
    st.session_state.shopvoice_session_id = data["session_id"]
    st.session_state.messages.append({"role": "assistant", "text": data["greeting"]})
    return data


def send_text(text: str):
    sid = st.session_state.shopvoice_session_id
    resp = requests.post(
        f"{API_URL}/sessions/{sid}/text",
        json={"text": text},
        stream=True,
    )
    return parse_sse_response(resp)


def send_audio(audio_bytes: bytes):
    sid = st.session_state.shopvoice_session_id
    resp = requests.post(
        f"{API_URL}/sessions/{sid}/audio",
        files={"audio": ("recording.wav", audio_bytes, "audio/wav")},
        stream=True,
    )
    return parse_sse_response(resp)


def parse_sse_response(resp) -> dict:
    """Parse SSE stream, return final state."""
    result = {"transcription": None, "text": "", "cart": None, "session_complete": False}
    for line in resp.iter_lines():
        if line and line.startswith(b"data: "):
            try:
                event = json.loads(line[6:])
            except Exception:
                continue
            if event.get("type") == "transcription":
                result["transcription"] = event["text"]
            elif event.get("type") == "text_delta":
                result["text"] += event.get("text", "")
            elif event.get("type") == "done":
                result["text"] = event.get("text", result["text"])
                result["cart"] = event.get("cart")
                result["session_complete"] = event.get("session_complete", False)
    return result


def get_tts_audio(text: str) -> bytes | None:
    sid = st.session_state.shopvoice_session_id
    try:
        resp = requests.get(f"{API_URL}/sessions/{sid}/tts", params={"text": text})
        if resp.ok:
            return resp.content
    except Exception:
        pass
    return None


def autoplay_audio(audio_bytes: bytes):
    """Inject base64 audio into the page for autoplay."""
    b64 = base64.b64encode(audio_bytes).decode()
    audio_html = f"""
    <audio autoplay>
      <source src="data:audio/mp3;base64,{b64}" type="audio/mp3">
    </audio>
    """
    st.markdown(audio_html, unsafe_allow_html=True)


# ── Layout ─────────────────────────────────────────────────────────────────
col_chat, col_cart = st.columns([3, 1])

with col_chat:
    st.markdown("## 🛒 ShopVoice")
    st.caption("Your AI voice shopping assistant")

    # ── Start session ──
    if not st.session_state.shopvoice_session_id:
        st.markdown("### Welcome! Choose your store to begin.")
        retailer = st.selectbox("Store", ["mock (Demo)", "shopify"])
        retailer_id = retailer.split(" ")[0]

        if st.button("🎙️ Start Shopping", type="primary", use_container_width=True):
            with st.spinner("Starting session..."):
                start_session(retailer_id)
            st.rerun()

    else:
        # ── Chat history ──
        chat_container = st.container()
        with chat_container:
            for msg in st.session_state.messages:
                role = msg["role"]
                text = msg["text"]
                if role == "user":
                    st.markdown(f'<div class="chat-bubble-user">🧑 {text}</div>', unsafe_allow_html=True)
                else:
                    st.markdown(f'<div class="chat-bubble-assistant">🤖 {text}</div>', unsafe_allow_html=True)
            st.markdown("<div style='clear:both'></div>", unsafe_allow_html=True)

        if st.session_state.session_complete:
            st.success("✅ Order placed! Your session is complete.")
            if st.button("Start New Shopping Session"):
                for key in ["shopvoice_session_id", "messages", "cart", "session_complete", "order"]:
                    st.session_state.pop(key, None)
                init_session()
                st.rerun()
        else:
            # ── Input area ──
            st.markdown("---")
            input_col1, input_col2 = st.columns([5, 1])

            with input_col1:
                user_text = st.text_input(
                    "Type your message",
                    placeholder="e.g. 'Add milk, chicken, and broccoli'",
                    label_visibility="collapsed",
                    key="text_input",
                )

            with input_col2:
                send_btn = st.button("Send ➤", use_container_width=True)

            # ── Voice recording ──
            st.markdown("**Or use voice:**")
            audio_bytes = audio_recorder(
                text="🎙️ Click to record",
                recording_color="#e74c3c",
                neutral_color="#0066cc",
                icon_size="2x",
            )

            # Handle text send
            if send_btn and user_text.strip():
                st.session_state.messages.append({"role": "user", "text": user_text})
                with st.spinner("ShopVoice is thinking..."):
                    result = send_text(user_text)
                if result["text"]:
                    st.session_state.messages.append({"role": "assistant", "text": result["text"]})
                    if result.get("cart"):
                        st.session_state.cart = result["cart"]
                    if result.get("session_complete"):
                        st.session_state.session_complete = True
                    # Play TTS
                    tts = get_tts_audio(result["text"])
                    if tts:
                        autoplay_audio(tts)
                st.rerun()

            # Handle voice input
            if audio_bytes:
                with st.spinner("Transcribing and processing..."):
                    result = send_audio(audio_bytes)
                if result.get("transcription"):
                    st.session_state.messages.append({"role": "user", "text": result["transcription"]})
                if result["text"]:
                    st.session_state.messages.append({"role": "assistant", "text": result["text"]})
                    if result.get("cart"):
                        st.session_state.cart = result["cart"]
                    if result.get("session_complete"):
                        st.session_state.session_complete = True
                    tts = get_tts_audio(result["text"])
                    if tts:
                        autoplay_audio(tts)
                st.rerun()


# ── Cart sidebar ───────────────────────────────────────────────────────────
with col_cart:
    st.markdown("### 🛒 Your Cart")

    cart = st.session_state.cart
    items = cart.get("items", [])

    if not items:
        st.caption("Your cart is empty")
    else:
        for item in items:
            st.markdown(
                f'<div class="cart-item">'
                f'<strong>{item["name"]}</strong><br>'
                f'Qty: {item["qty"]} × ${item["unit_price"]:.2f}<br>'
                f'<em>${item["line_total"]:.2f}</em>'
                f'</div>',
                unsafe_allow_html=True
            )

        st.markdown("---")
        st.markdown(f"Subtotal: **${cart.get('subtotal', 0):.2f}**")
        st.markdown(f"Tax (8%): ${cart.get('tax', 0):.2f}")
        st.markdown(
            f'<div class="total-row">Total: ${cart.get("total", 0):.2f}</div>',
            unsafe_allow_html=True
        )

    if st.session_state.order:
        st.markdown("---")
        order = st.session_state.order
        st.success(f"Order #{order.get('order_id', '')}")
        st.markdown(f"Delivery: {order.get('delivery_estimate', '')}")
