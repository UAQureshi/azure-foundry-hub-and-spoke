"""POST /chat endpoint."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..agents.hub import Hub
from ..auth import require_api_key
from ..models import ChatRequest, ChatResponse

router = APIRouter(tags=["chat"], dependencies=[Depends(require_api_key)])


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request) -> ChatResponse:
    hub: Hub = request.app.state.hub
    return await hub.handle(req)
