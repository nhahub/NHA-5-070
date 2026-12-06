
import threading
import uuid

from souqsmart.agent.shopping_agent import create_shopping_chat
from souqsmart.agent.multi_agent import create_agent_chats


class SessionManager:
    """
    Manage independent Gemini chat sessions.

    Sessions are stored in memory and will be lost
    when the API process restarts.
    """

    def __init__(self):
        self._sessions = {}
        self._lock = threading.RLock()

    def create_session(self):
        session_id = str(uuid.uuid4())
        chat = create_shopping_chat()
        agents = None

        with self._lock:
            self._sessions[session_id] = {
                "chat": chat,
                "agents": agents,
                "lock": threading.Lock(),
                # Explicit shopping requirements persist only within this session.
                "constraints": {},
                # Canonical product IDs already displayed in this session.
                "shown_product_ids": [],
            }

        return session_id

    def get_session(self, session_id: str):
        with self._lock:
            return self._sessions.get(session_id)

    def get_or_create_session(self, session_id=None):
        if session_id:
            session = self.get_session(session_id)

            if session is None:
                raise KeyError("Session not found.")

            return session_id, session

        new_session_id = self.create_session()
        return new_session_id, self.get_session(new_session_id)

    def delete_session(self, session_id: str):
        with self._lock:
            return self._sessions.pop(session_id, None) is not None


session_manager = SessionManager()
