"""
Chat API Router exposing the LLM completion endpoint.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.llm import get_llm_gateway
from app.llm.gateway import LLMGateway
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.chat import ChatService

router = APIRouter(prefix="/api/v1", tags=["Chat"])


def get_chat_service(
    llm_gateway: Annotated[LLMGateway, Depends(get_llm_gateway)],
) -> ChatService:
    """Dependency provider for ChatService."""
    return ChatService(llm_client=llm_gateway)


@router.post("/chat", response_model=ChatResponse, summary="Submit Chat Prompt")
async def chat_endpoint(
    http_request: Request,
    chat_request: ChatRequest,
    chat_service: Annotated[ChatService, Depends(get_chat_service)],
    x_request_id: Annotated[str | None, Header(alias="X-Request-ID")] = None,
) -> ChatResponse:
    """
    Submit a prompt to the LLM Gateway and receive a structured response.
    """
    request_id = (
        x_request_id
        or getattr(http_request.state, "request_id", None)
        or f"req-{uuid.uuid4().hex[:12]}"
    )
    return await chat_service.process_chat(request=chat_request, request_id=request_id)
