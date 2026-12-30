"""Text-only subset of the OpenAI Chat Completions request."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Role = Literal["system", "developer", "user", "assistant"]
ModelName = Literal["dpdp-mock"]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class TextPart(ClosedModel):
    type: Literal["text"]
    text: str = Field(max_length=4000, repr=False)


class Message(ClosedModel):
    role: Role
    content: str | list[TextPart] = Field(repr=False)

    @property
    def text(self) -> str:
        # Join before detection so a phone split between parts is still visible.
        if isinstance(self.content, str):
            return self.content
        return "".join(part.text for part in self.content)

    @model_validator(mode="after")
    def check_text(self) -> Self:
        if isinstance(self.content, list) and len(self.content) > 64:
            raise ValueError("Too many text parts.")
        if not self.text.strip() or len(self.text) > 4000:
            raise ValueError("Expected 1 to 4000 characters of nonblank text.")
        return self


class CompletionRequest(ClosedModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "model": "dpdp-mock",
        "messages": [
            {"role": "system", "content": "Help with UPI payments."},
            {"role": "user", "content": "मेरा फोन ९८७६५४३२१०, UPI asha@demo. Refund pending hai."},
        ],
        "stream": False,
    }]})

    model: ModelName
    messages: list[Message] = Field(min_length=1, max_length=32, repr=False)
    stream: bool = False
    # The deterministic mock accepts these SDK options but has no sampler.
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    max_tokens: int | None = Field(default=None, gt=0)
    max_completion_tokens: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def check_conversation(self) -> Self:
        if sum(len(message.text) for message in self.messages) > 16000:
            raise ValueError("Conversation too long.")
        if self.max_tokens is not None and self.max_completion_tokens is not None:
            raise ValueError("Use one token limit.")
        return self
