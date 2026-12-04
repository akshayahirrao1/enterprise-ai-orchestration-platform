"""
Chat Service orchestrating chat requests, model routing, and LLM Gateway execution.
"""

from app.llm.base import BaseLLMClient
from app.llm.gateway import LLMGateway
from app.orchestrator.model_router import ModelRouter, RoutingContext
from app.schemas.chat import ChatRequest, ChatResponse, RoutingMetadata, UsageMetadata
from app.security.guardrails import GuardrailEngine, get_guardrail_engine


class ChatService:
    """
    Coordinates chat completion requests, intelligent model routing, and LLM execution.
    """

    def __init__(
        self,
        llm_client: LLMGateway | BaseLLMClient,
        model_router: ModelRouter | None = None,
        guardrail_engine: GuardrailEngine | None = None,
    ):
        self.llm_client = llm_client
        self.model_router = model_router
        self.guardrail_engine = guardrail_engine or get_guardrail_engine()

    async def process_chat(self, request: ChatRequest, request_id: str) -> ChatResponse:
        """
        Route the request to the optimal model, invoke the LLM Gateway, and return telemetry.
        """
        self.guardrail_engine.validate_input(request.prompt, request_id=request_id)
        selected_model = request.model
        selected_provider = request.provider
        routing_metadata: RoutingMetadata | None = None

        if self.model_router is not None:
            available_providers = (
                set(self.llm_client.providers.keys())
                if isinstance(self.llm_client, LLMGateway)
                else {self.llm_client.provider_name}
            )
            ctx = RoutingContext(
                prompt=request.prompt,
                system_prompt=request.system_prompt,
                task_type=request.task_type,
                latency_sla=request.latency_sla,
                required_capability=request.required_capability,
                max_tokens=request.max_tokens,
                explicit_model=request.model,
                explicit_provider=request.provider,
                available_providers=available_providers,
            )
            decision = self.model_router.route(ctx)
            selected_model = decision.model_id
            selected_provider = decision.provider
            routing_metadata = RoutingMetadata(
                selected_model=decision.model_id,
                selected_provider=decision.provider,
                tier=decision.tier,
                task_type=decision.task_type,
                complexity=decision.complexity,
                reason=decision.reason,
            )

        if isinstance(self.llm_client, LLMGateway):
            result = await self.llm_client.generate(
                prompt=request.prompt,
                model=selected_model,
                provider=selected_provider,
                system_prompt=request.system_prompt,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                request_id=request_id,
            )
        else:
            result = await self.llm_client.generate(
                prompt=request.prompt,
                model=selected_model,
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

        safe_content = self.guardrail_engine.sanitize_output(
            result.content,
            request_id=request_id,
        ).sanitized_text

        return ChatResponse(
            response=safe_content,
            model=result.model,
            provider=result.provider,
            usage=usage,
            request_id=request_id,
            fallback_used=result.fallback_used,
            attempts=result.attempts,
            routing=routing_metadata,
        )
