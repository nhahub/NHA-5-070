
from google import genai

from souqsmart.core.config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    validate_settings,
)


validate_settings()

client = genai.Client(api_key=GEMINI_API_KEY)


def generate_text(prompt: str) -> str:
    """Generate a text response using the configured Gemini model."""

    if not prompt.strip():
        raise ValueError("Prompt cannot be empty.")

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
    )

    if not response.text:
        raise RuntimeError("Gemini returned an empty response.")

    return response.text
