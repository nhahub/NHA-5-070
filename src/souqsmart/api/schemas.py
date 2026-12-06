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
    request_id: str
    agent_type: str
    reply: str
    tool_results: list[dict] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    service: str


class FeedbackRequest(BaseModel):
    session_id: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    agent_type: str = Field(pattern=r"^(search|comparison|supervisor)$")
    rating: str = Field(pattern=r"^(good|partial|bad)$")
    reason: str = Field(pattern=r"^(relevance|price_accuracy|comparison_quality|other)$")
    product_ids: list[str] = Field(default_factory=list, max_length=20)
    comment: str | None = Field(default=None, max_length=1000)
