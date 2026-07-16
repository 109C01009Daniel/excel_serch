"""
FastAPI 主程式
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from api.routers.chat import router as chat_router

app = FastAPI(title="Excel 智能問答系統")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router, prefix="/api")

app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")), name="static")

@app.get("/", response_class=HTMLResponse)
async def index():
    with open(os.path.join(os.path.dirname(__file__), "chat.html"), encoding="utf-8") as f:
        return f.read()


@app.get("/graph", response_class=HTMLResponse)
async def graph_page():
    with open(os.path.join(os.path.dirname(__file__), "graph.html"), encoding="utf-8") as f:
        return f.read()
