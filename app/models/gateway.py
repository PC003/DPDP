"""Public gateway messages. The caller cannot supply a destination or mask overrides."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    message: str = Field(
        strict=True, min_length=1, max_length=4000, repr=False,
        examples=["Order 9876543210, मेरा फोन ८७६५४३२१०९ और UPI asha@demo है। Refund pending hai."],
    )
    policy: Literal["payments", "strict"] = "payments"

    @field_validator("message")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message cannot be blank.")
        return value  # Keep whitespace and original character positions.


class ChatResponse(BaseModel):
    request_id: UUID
    destination: str
    policy: str
    redaction_counts: dict[str, int]
    redacted_text: str = Field(repr=False)
    reply: str = Field(repr=False)
