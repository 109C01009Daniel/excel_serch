"""
Chat API 端點
"""
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from agent.lc_agent import run, run_streaming, reset_session, get_history, get_graph_definition

router = APIRouter()


class ChatRequest(BaseModel):
    session_id: str
    message: str

class ResetRequest(BaseModel):
    session_id: str


@router.post("/chat")
async def chat(req: ChatRequest):
    result = run(req.session_id, req.message)
    return {
        "type":       result["type"],
        "content":    result["content"],
        "sources":    result["sources"],
        "tool_calls": result["tool_calls"]
    }


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    return StreamingResponse(
        run_streaming(req.session_id, req.message),
        media_type="text/event-stream",
        headers={
            "Cache-Control":    "no-cache",
            "X-Accel-Buffering": "no",   # 讓 nginx 不緩衝 SSE
        }
    )


@router.post("/reset")
async def reset(req: ResetRequest):
    reset_session(req.session_id)
    return {"status": "ok"}


@router.get("/history/{session_id}")
async def history(session_id: str):
    return {"history": get_history(session_id)}


@router.get("/graph-definition")
async def graph_definition():
    return get_graph_definition()
