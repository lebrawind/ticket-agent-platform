from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.rag.service import RagService

router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user)])


class AskRequest(BaseModel):
    question: str
    top_k: int | None = None


def get_rag(request: Request) -> RagService:
    return request.app.state.rag_service


@router.post("/ask")
def ask(request: AskRequest, rag: RagService = Depends(get_rag)) -> dict:
    return rag.ask(request.question, request.top_k)


@router.get("/ask")
def ask_get(q: str = Query(min_length=1), top_k: int | None = None,
            rag: RagService = Depends(get_rag)) -> dict:
    return rag.ask(q, top_k)


@router.post("/ask/stream")
async def ask_stream(request: AskRequest, rag: RagService = Depends(get_rag)):
    async def events():
        try:
            async for event in rag.stream_answer(request.question, request.top_k):
                yield f"event: {event['event']}\ndata: {json.dumps(event['data'], ensure_ascii=False)}\n\n"
        except Exception as exc:
            payload = {"code": "ASK_STREAM_FAILED", "message": str(exc)}
            yield f"event: error\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )