import logging

from fastapi import APIRouter, HTTPException

from souqsmart.agent.shopping_agent import chat_with_agent
from souqsmart.api.schemas import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
)
from souqsmart.api.session_manager import session_manager


logger = logging.getLogger("souqsmart.api")

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health_check():
    return {
        "status": "healthy",
        "service": "SouqSmart API",
    }


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):

    if not request.message.strip():
        raise HTTPException(
            status_code=422,
            detail="Message cannot be empty.",
        )

    try:
        session_id, session = (
            session_manager.get_or_create_session(
                request.session_id
            )
        )

        # Prevent simultaneous messages from interfering
        # with the same Gemini chat session.
        tool_results: list[dict] = []

        with session["lock"]:
            reply = chat_with_agent(
                session["chat"],
                request.message,
                tool_results=tool_results,
            )

        return ChatResponse(
            session_id=session_id,
            reply=reply,
            tool_results=tool_results,
        )

    except KeyError:
        raise HTTPException(
            status_code=404,
            detail="Session not found.",
        )

    except Exception:
        logger.exception("Chat request failed")

        raise HTTPException(
            status_code=500,
            detail="An internal error occurred while processing the request.",
        )


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str):

    deleted = session_manager.delete_session(session_id)

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail="Session not found.",
        )

    return {
        "message": "Session deleted successfully."
    }
