"""
api/main.py — ShopVoice FastAPI backend.

Endpoints:
  POST /sessions                    — create a new shopping session
  POST /sessions/{id}/text          — send a text message (returns SSE stream)
  POST /sessions/{id}/audio         — send audio (STT → agent → TTS, returns SSE)
  GET  /sessions/{id}/tts           — convert text to speech (GET with ?text=...)
  GET  /sessions/{id}               — get session state
  DELETE /sessions/{id}             — end session

Run with:
  uvicorn api.main:app --reload --port 8000
"""
import os
import json
import asyncio
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException, UploadFile, File, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

from api.sessions import create_session, get_session, save_session, delete_session
from agent.graph import agent_turn
from agent.voice import transcribe_audio, synthesize_speech, synthesize_speech_stream
from models import AgentState

app = FastAPI(title="ShopVoice API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request/Response schemas ───────────────────────────────────────────────

class CreateSessionRequest(BaseModel):
    retailer_id: str = "mock"

class TextMessageRequest(BaseModel):
    text: str


# ── Helpers ────────────────────────────────────────────────────────────────

def sse_event(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


async def stream_agent(state: AgentState, user_text: str) -> AsyncGenerator[str, None]:
    """Run agent and yield SSE events."""
    async for event in agent_turn(state, user_text):
        if event["type"] == "done":
            # Save updated state
            save_session(event["state"])
            yield sse_event({
                "type": "done",
                "text": event["text"],
                "cart": event["state"].cart.model_dump(),
                "session_complete": event["state"].session_complete,
            })
        elif event["type"] == "error":
            yield sse_event(event)
        else:
            yield sse_event(event)


# ── Routes ─────────────────────────────────────────────────────────────────

@app.post("/sessions")
async def create_new_session(req: CreateSessionRequest):
    """Create a session. Returns session_id and a greeting."""
    state = create_session(req.retailer_id)

    # Generate greeting
    greeting = (
        "Hi! I'm your ShopVoice assistant. "
        "Just tell me what you'd like to add to your cart, "
        "and I'll take care of the rest. What are we shopping for today?"
    )
    state.messages.append({"role": "assistant", "content": greeting})
    save_session(state)

    return {
        "session_id": state.session_id,
        "retailer_id": state.retailer_id,
        "greeting": greeting,
    }


@app.get("/sessions/{session_id}")
async def get_session_state(session_id: str):
    state = get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": state.session_id,
        "cart": state.cart.model_dump(),
        "session_complete": state.session_complete,
        "order": state.order.model_dump() if state.order else None,
    }


@app.post("/sessions/{session_id}/text")
async def send_text_message(session_id: str, req: TextMessageRequest):
    """Send text input → streamed SSE response from agent."""
    state = get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")
    if state.session_complete:
        raise HTTPException(status_code=400, detail="Session already complete")

    return StreamingResponse(
        stream_agent(state, req.text),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/sessions/{session_id}/audio")
async def send_audio_message(session_id: str, audio: UploadFile = File(...)):
    """
    Upload audio → STT → agent → SSE stream.
    The SSE stream includes a 'transcription' event first, then normal agent events.
    """
    state = get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")
    if state.session_complete:
        raise HTTPException(status_code=400, detail="Session already complete")

    audio_bytes = await audio.read()
    mime_type = audio.content_type or "audio/webm"

    async def stream_with_transcription():
        # Transcribe first
        try:
            user_text = await transcribe_audio(audio_bytes, mime_type)
        except Exception as e:
            yield sse_event({"type": "error", "message": f"Transcription failed: {e}"})
            return

        yield sse_event({"type": "transcription", "text": user_text})

        # Then stream agent response
        async for chunk in stream_agent(state, user_text):
            yield chunk

    return StreamingResponse(
        stream_with_transcription(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/sessions/{session_id}/tts")
async def text_to_speech(session_id: str, text: str = Query(...)):
    """Convert text → MP3 audio bytes. Used by the frontend to play agent responses."""
    if not get_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")

    audio_bytes = await synthesize_speech(text)
    return Response(content=audio_bytes, media_type="audio/mpeg")


@app.get("/sessions/{session_id}/tts/stream")
async def text_to_speech_stream(session_id: str, text: str = Query(...)):
    """Streaming TTS for lower latency playback."""
    if not get_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")

    return StreamingResponse(
        synthesize_speech_stream(text),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-cache"},
    )


@app.delete("/sessions/{session_id}")
async def end_session(session_id: str):
    delete_session(session_id)
    return {"message": "Session ended"}


@app.get("/health")
async def health():
    return {"status": "ok", "service": "ShopVoice API"}
