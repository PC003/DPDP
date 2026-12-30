"""Build private mock requests from redaction results and allowlisted roles."""

import asyncio

import httpx

from app.mock_llm import MockConversation, MockPrompt, MockReply, MockTurn, mock_llm
from app.models.completions import Role
from app.services.redactor import RedactionResult


DESTINATION = "mock-llm"
TIMEOUT_SECONDS = 5


async def forward_to_mock(result: RedactionResult) -> str:
    return await _post("/generate", MockPrompt(message=result.redacted_text))


async def forward_conversation(roles: list[Role], results: list[RedactionResult]) -> str:
    turns = [
        MockTurn(role=role, content=result.redacted_text)
        for role, result in zip(roles, results, strict=True)
    ]
    return await _post("/generate/chat", MockConversation(messages=turns))


async def _post(path: str, prompt: MockPrompt | MockConversation) -> str:
    """Send only the processed payload to a separate, in-process ASGI app."""
    transport = httpx.ASGITransport(app=mock_llm)
    async with asyncio.timeout(TIMEOUT_SECONDS), httpx.AsyncClient(
        transport=transport, base_url="http://mock-llm.invalid", trust_env=False,
    ) as client:
        response = await client.post(path, json=prompt.model_dump())
        response.raise_for_status()
        return MockReply.model_validate_json(response.content).reply
