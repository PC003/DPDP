"""Private, deterministic stand-in for an LLM. No model, external API or storage."""

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

from app.models.completions import ClosedModel, Role


mock_llm = FastAPI(openapi_url=None)


class MockPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    message: str = Field(strict=True, min_length=1, repr=False)


class MockReply(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    reply: str = Field(strict=True, min_length=1, repr=False)


class MockTurn(ClosedModel):
    role: Role
    content: str = Field(min_length=1, repr=False)


class MockConversation(ClosedModel):
    messages: list[MockTurn] = Field(min_length=1, repr=False)


@mock_llm.post("/generate/chat")
async def generate_chat(prompt: MockConversation) -> MockReply:
    """Use the latest user turn for the canned answer."""
    latest = next((m for m in reversed(prompt.messages) if m.role == "user"), prompt.messages[-1])
    return await generate(MockPrompt(message=latest.content))


@mock_llm.post("/generate")
async def generate(prompt: MockPrompt) -> MockReply:
    text = prompt.message.casefold()
    if any(word in text for word in ("refund", "रिफंड", "वापस", "परत", "ফেরত")):
        return MockReply(reply="You can check the refund status in your payment history.")
    if "[otp]" in text:
        return MockReply(reply="Keep your OTP private. You can describe the issue without sharing it.")
    return MockReply(reply="Please describe what happened when you tried to make the payment.")
