"""
Chat Service orchestrating chat requests and interacting with the LLM Gateway.
"""

from app.llm.base import BaseLLMClient
from app.llm.gateway import LLMGateway
from app.schemas.chat import ChatRequest, ChatResponse, UsageMetadata


class ChatService:
    """
    Coordinates chat completion requests, business rules, and LLM Gateway execution.
    """

    def __init__(self, llm_client: LLMGateway | BaseLLMClient):
        self.llm_client = llm_client

    async def process_chat(self, request: ChatRequest, request_id: str) -> ChatResponse:
        """
        Process a chat request through the LLM Gateway and return validated response.
        """
        if isinstance(self.llm_client, LLMGateway):
            result = await self.llm_client.generate(
                prompt=request.prompt,
                model=request.model,
                provider=request.provider,
                system_prompt=request.system_prompt,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                request_id=request_id,
            )
        else:
            result = await self.llm_client.generate(
                prompt=request.prompt,
                model=request.model,
                system_prompt=request.system_prompt,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                request_id=request_id,
            )

        usage = UsageMetadata(
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.prompt_tokens + result.completion_tokens,
            duration_ms=result.duration_ms,
            estimated_cost_usd=result.estimated_cost_usd,
        )

        return ChatResponse(
            response=result.content,
            model=result.model,
            provider=result.provider,
            usage=usage,
            request_id=request_id,
            fallback_used=result.fallback_used,
            attempts=result.attempts,
        )
