from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(
        min_length=1,
        description="Customer message",
    )

    session_id: str | None = Field(
        default=None,
        description="Existing conversation session ID",
    )


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_results: list[dict] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    service: str
