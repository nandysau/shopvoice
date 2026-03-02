# ShopVoice MVP

An embeddable AI voice shopping assistant powered by OpenAI GPT-4o + Whisper + TTS.

Users speak what they want → AI confirms items → builds cart → places order.

---

## Project Structure

```
shopvoice/
├── models.py                    # Shared Pydantic data models
├── requirements.txt
├── .env.example                 # Copy to .env and fill in your keys
│
├── agent/
│   ├── graph.py                 # LangGraph-style agent (GPT-4o + tool use)
│   └── voice.py                 # OpenAI Whisper (STT) + TTS
│
├── retailer/
│   ├── base.py                  # Abstract connector interface (7 methods)
│   ├── registry.py              # Maps retailer_id → connector class
│   ├── mock/connector.py        # In-memory demo connector (no API needed)
│   └── shopify/connector.py     # Real Shopify Storefront + Admin API
│
├── api/
│   ├── main.py                  # FastAPI backend
│   └── sessions.py              # In-memory session store
│
├── frontend/
│   └── app.py                   # Streamlit demo UI
│
└── tests/
    └── test_agent.py            # Integration tests
```

---

## Quick Start

### 1. Clone and set up

```bash
git clone <your-repo>
cd shopvoice

python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

pip install -r requirements.txt
pip install audio-recorder-streamlit   # for Streamlit voice recording
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env`:
```
OPENAI_API_KEY=sk-your-real-key-here
RETAILER_ID=mock    # Start with mock — no other keys needed
```

### 3. Run the backend

```bash
# From the shopvoice/ directory
uvicorn api.main:app --reload --port 8000
```

Visit http://localhost:8000/docs to see the API docs.

### 4. Run the Streamlit frontend

```bash
# In a new terminal, from the shopvoice/ directory
streamlit run frontend/app.py
```

Visit http://localhost:8501

---

## How It Works

### The Agent Loop (agent/graph.py)

The agent is a GPT-4o model with 6 tools:

| Tool | What it does |
|------|-------------|
| `search_products` | Searches the retailer catalog |
| `add_to_cart` | Adds a confirmed item |
| `get_cart` | Fetches current cart |
| `update_cart_item` | Changes qty or removes item |
| `get_payment_methods` | Gets saved payment options |
| `place_order` | Submits the order |

GPT-4o decides when to call each tool. The conversation flows naturally — no rigid state machine.

### Voice Pipeline (agent/voice.py)

```
Browser mic → audio bytes → Whisper STT → text
                                              ↓
                                          GPT-4o agent
                                              ↓
                                          response text → OpenAI TTS → MP3 → browser
```

### Retailer Connectors (retailer/)

To add a new retailer, create `retailer/<name>/connector.py` and implement 7 methods:

```python
class MyRetailerConnector(BaseConnector):
    async def search_products(self, query, limit=5): ...
    async def get_product_details(self, product_id): ...
    async def add_to_cart(self, product_id, qty): ...
    async def get_cart(self): ...
    async def update_cart_item(self, item_id, qty): ...
    async def get_payment_methods(self): ...
    async def place_order(self, payment_method_id): ...
```

Then register in `retailer/registry.py`:
```python
elif retailer_id == "myretailer":
    from retailer.myretailer.connector import MyRetailerConnector
    return MyRetailerConnector()
```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/sessions` | Create session, get greeting |
| POST | `/sessions/{id}/text` | Send text → SSE stream |
| POST | `/sessions/{id}/audio` | Send audio → STT → SSE stream |
| GET | `/sessions/{id}/tts?text=...` | Convert text → MP3 |
| GET | `/sessions/{id}` | Get session state + cart |
| DELETE | `/sessions/{id}` | End session |

All agent responses are **Server-Sent Events (SSE)** with these event types:

```json
{"type": "transcription", "text": "add milk"}           // audio only
{"type": "text_delta", "text": "I found ..."}            // streaming text
{"type": "tool_call", "name": "search_products", ...}    // tool being called
{"type": "tool_result", "name": "...", "result": "..."}  // tool result
{"type": "done", "text": "...", "cart": {...}}            // final event
```

---

## Embedding in a Retailer App

### JavaScript (vanilla)

```javascript
// 1. Create session
const session = await fetch('https://your-shopvoice-api.com/sessions', {
  method: 'POST',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({retailer_id: 'your_retailer'})
}).then(r => r.json());

const sessionId = session.session_id;

// 2. Play greeting
const audio = new Audio(`/sessions/${sessionId}/tts?text=${encodeURIComponent(session.greeting)}`);
audio.play();

// 3. Send text message and stream response
const eventSource = new EventSource(`/sessions/${sessionId}/text-stream?text=add+milk`);
eventSource.onmessage = (e) => {
  const event = JSON.parse(e.data);
  if (event.type === 'done') {
    updateCartUI(event.cart);
    playTTS(event.text, sessionId);
  }
};
```

### React component snippet

```jsx
import { useState } from 'react';

function ShopVoiceButton({ retailerId }) {
  const [sessionId, setSessionId] = useState(null);
  const [transcript, setTranscript] = useState('');

  const startSession = async () => {
    const res = await fetch('/sessions', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({retailer_id: retailerId})
    }).then(r => r.json());
    setSessionId(res.session_id);
  };

  // ... rest of component
}
```

---

## Shopify Setup

1. Create a **Storefront API** token in your Shopify admin:
   `Settings → Apps → Develop apps → Create an app → Storefront API → Allow custom storefront app`

2. Create an **Admin API** token (for draft orders):
   `Settings → Apps → Develop apps → Admin API → Orders (read+write)`

3. Update `.env`:
   ```
   RETAILER_ID=shopify
   SHOPIFY_STORE_URL=https://your-store.myshopify.com
   SHOPIFY_STOREFRONT_TOKEN=your-storefront-token
   SHOPIFY_ADMIN_TOKEN=your-admin-token
   ```

---

## Running Tests

```bash
# Mock connector only (no API key needed)
pytest tests/ -v -k "MockConnector"

# Full suite (requires OPENAI_API_KEY)
pytest tests/ -v

# Quick smoke test
python tests/test_agent.py
```

---

## Day-by-Day Build Plan

| Day | Goal |
|-----|------|
| **Day 1** | `pip install`, set `.env`, run `python tests/test_agent.py` — text-only agent working |
| **Day 2** | `uvicorn api.main:app` — API running, test with `/docs` |
| **Day 3** | `streamlit run frontend/app.py` — full UI with voice |
| **Day 4** | Wire to a real Shopify dev store |

---

## Production Checklist

- [ ] Replace in-memory sessions with Redis
- [ ] Add JWT authentication
- [ ] Rate limit the `/audio` endpoint
- [ ] Store conversation logs to database
- [ ] Add retry logic for OpenAI API calls
- [ ] Deploy FastAPI with gunicorn + nginx
- [ ] Enable HTTPS
- [ ] Remove PII from logs
