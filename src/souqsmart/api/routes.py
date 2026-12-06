
import logging
import uuid
from threading import Lock

from fastapi import APIRouter, HTTPException

from souqsmart.api.schemas import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
    FeedbackRequest,
)
from souqsmart.api.session_manager import session_manager
from souqsmart.retrieval import retriever
from souqsmart.agent.multi_agent import run_multi_agent_turn, create_agent_chats
from souqsmart.feedback.service import save_feedback, get_feedback_analytics


logger = logging.getLogger("souqsmart.api")

router = APIRouter()

# ---------------------------------------------------------------------
# Analytics counters
# ---------------------------------------------------------------------

_analytics_lock = Lock()

_analytics = {
    "total_searches": 0,
    "total_comparisons": 0,
    "products_returned": 0,
}


def record_analytics(tool_results: list[dict]) -> None:
    """Record successful shopping tool executions."""

    with _analytics_lock:
        for item in tool_results:
            tool = item.get("tool")
            results = item.get("results")

            if tool == "search_products":
                _analytics["total_searches"] += 1

                if isinstance(results, list):
                    _analytics["products_returned"] += len(results)

            elif tool == "compare_products":
                _analytics["total_comparisons"] += 1


def get_analytics() -> dict:
    """Return aggregate usage and embedding-cache statistics."""

    with _analytics_lock:
        stats = dict(_analytics)

    cache = retriever._cached_query_embedding.cache_info()

    total_cache_requests = cache.hits + cache.misses

    stats.update({
        "cache_hits": cache.hits,
        "cache_misses": cache.misses,
        "cache_size": cache.currsize,
        "cache_capacity": cache.maxsize,
        "cache_hit_rate": (
            round(cache.hits / total_cache_requests * 100, 2)
            if total_cache_requests > 0
            else 0.0
        ),
    })

    return stats


# ---------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------

@router.get("/health", response_model=HealthResponse)
def health_check():
    return {
        "status": "healthy",
        "service": "SouqSmart API",
    }


# ---------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------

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

        request_id = str(uuid.uuid4())
        with session["lock"]:
            if session.get("agents") is None:
                session["agents"] = create_agent_chats()
            reply, agent_type = run_multi_agent_turn(
                session["agents"],
                request.message,
                tool_results=tool_results,
                constraints=session["constraints"],
                shown_product_ids=session["shown_product_ids"],
            )

        # Record tool executions after successful chat processing.
        record_analytics(tool_results)

        return ChatResponse(
            session_id=session_id,
            request_id=request_id,
            agent_type=agent_type,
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



# ---------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------

@router.get("/analytics")
def analytics():
    stats = get_analytics()
    stats["feedback"] = get_feedback_analytics()
    return stats


@router.post("/feedback")
def submit_feedback(request: FeedbackRequest):
    try:
        saved = save_feedback(
            session_id=request.session_id, request_id=request.request_id,
            agent_type=request.agent_type, rating=request.rating, reason=request.reason,
            product_ids=request.product_ids, comment=request.comment,
        )
        return {"status": "saved", **saved}
    except Exception as exc:
        # Duplicate submissions for the same request are rejected clearly.
        if "UNIQUE constraint failed" in str(exc):
            raise HTTPException(status_code=409, detail="Feedback already submitted for this request.")
        logger.exception("Feedback submission failed")
        raise HTTPException(status_code=500, detail="Could not save feedback.")


# ---------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------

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
