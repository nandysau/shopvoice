"""
api/sessions.py — In-memory session store for MVP.
Replace with Redis + DB in production.
"""
import uuid
from models import AgentState

_sessions: dict[str, AgentState] = {}


def create_session(retailer_id: str) -> AgentState:
    session_id = uuid.uuid4().hex
    state = AgentState(session_id=session_id, retailer_id=retailer_id)
    _sessions[session_id] = state
    return state


def get_session(session_id: str) -> AgentState | None:
    return _sessions.get(session_id)


def save_session(state: AgentState):
    _sessions[state.session_id] = state


def delete_session(session_id: str):
    _sessions.pop(session_id, None)
