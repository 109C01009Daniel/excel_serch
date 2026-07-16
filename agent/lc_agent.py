"""
LangGraph Agent — ReAct 模式
Think → Act → Reflect → 重複，直到可以回答或需要追問用戶

取代：agent_loop.py、decision.py、conversation.py
"""
import json
import re
import uuid
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from typing import TypedDict, Annotated, List, Dict, Optional, AsyncGenerator, Tuple
from langchain_core.messages import (
    AIMessage, HumanMessage, ToolMessage, BaseMessage, SystemMessage
)
from langchain_ollama import ChatOllama
from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import MemorySaver

from config import OLLAMA_MODEL, OLLAMA_BASE_URL, OLLAMA_CLIENT_KWARGS, OLLAMA_NUM_CTX
from tools.lc_tools import TOOLS, run_structured_tool
from tools.query_excel import describe_for_query
from prompts.lc_reflector import reflect
from prompts.lc_answer import generate_answer_from_text, generate_answer_from_history, generate_summary_answer
from prompts.lc_clarifier import clarify
from prompts.lc_summarizer import summarize

MAX_ITERATIONS = 6
COMPRESS_TURN_THRESHOLD = 4    # 每 4 輪觸發一次壓縮
COMPRESS_CHAR_THRESHOLD  = 8000 # 或訊息總字數超過 8000 字
HISTORY_CONTENT_CHAR_LIMIT = 600 # 寫入訊息歷史的工具輸出上限（完整內容仍保留在 tool_results）

_TOOL_MAP = {t.name: t for t in TOOLS}
READ_TOOLS = {"read_file", "read_excel_full"}

# read_file/read_excel_full 失敗時的錯誤訊息前綴（見 tools/lc_tools.py、execute_node、auto_read_node）
_READ_ERROR_PREFIXES = ("檔案不存在：", "無法讀取檔案：", "工具執行失敗：", "自動讀取失敗：")


def _is_read_success(tr: Dict) -> bool:
    """判斷這筆 tool_result 是否為「成功讀取到內容」的 read_file/read_excel_full 結果。
    排除檔案不存在、讀取失敗等錯誤訊息——避免被誤判為「已讀取過」（route_after_reflect）
    或被當成檔案內容餵給 answer LLM（answer_node）。"""
    if tr.get("tool") not in READ_TOOLS:
        return False
    # Sheet 結構地圖只是 Stage 1（目錄），不算「已讀到內容」，需再做指定 sheet 的深讀。
    if (tr.get("data") or {}).get("read_mode") == "sheet_map":
        return False
    content = tr.get("content", "")
    return bool(content) and not content.startswith(_READ_ERROR_PREFIXES)


def _pending_sheet_map_path(tool_results: List[Dict]) -> Optional[str]:
    """回傳已取得 Sheet 結構地圖、但尚未對該檔做「指定 sheet 深讀」的 file_path。
    用來強制 agent 走完兩階段（先 map → 再鎖定 sheet 深讀），不讓它拿目錄硬回答。"""
    map_paths = []
    for tr in tool_results:
        data = tr.get("data") or {}
        if tr.get("tool") == "read_excel_full" and data.get("read_mode") == "sheet_map":
            path = data.get("file_path")
            if path and path not in map_paths:
                map_paths.append(path)
    if not map_paths:
        return None
    for tr in tool_results:
        data = tr.get("data") or {}
        if (tr.get("tool") == "read_excel_full"
                and data.get("read_mode") == "full_excel"
                and data.get("sheet_name")
                and data.get("file_path") in map_paths):
            map_paths.remove(data["file_path"])
    return map_paths[0] if map_paths else None


def _format_messages_for_log(messages) -> str:
    """將 messages 格式化為可讀的 prompt 預覽，供右側 log 面板顯示"""
    lines = []
    for m in messages:
        if isinstance(m, SystemMessage):
            c = m.content
            short = (c[:300] + "\n…（略）") if len(c) > 300 else c
            lines.append(f"[SYSTEM]\n{short}")
        elif isinstance(m, HumanMessage):
            lines.append(f"[USER]\n{m.content}")
        elif isinstance(m, AIMessage):
            if m.content:
                lines.append(f"[AI]\n{m.content}")
            elif getattr(m, "tool_calls", None):
                for tc in m.tool_calls:
                    lines.append(
                        f"[AI → TOOL CALL]\n{tc['name']}("
                        f"{json.dumps(tc['args'], ensure_ascii=False)})"
                    )
        elif isinstance(m, ToolMessage):
            c = m.content
            short = (c[:500] + "\n…（略）") if len(c) > 500 else c
            lines.append(f"[TOOL RESULT]\n{short}")
    return "\n\n".join(lines)


_RECORD_HEADER_RE = re.compile(r"^記錄\s*\d+（")
_SHEET_HEADER_RE  = re.compile(r"^=== Sheet：")
_ROW_DUMP_RE      = re.compile(r"^\s*R\d+:")


def _compact_tool_content_for_history(content: str) -> str:
    """
    把工具輸出壓縮成「寫入 messages 歷史」的精簡版本，給 think_node 判斷下一步用。
    完整內容不受影響，仍保留在 tool_results，本輪 answer_node 照常使用完整資料。

    - 命中模式（記錄 N（Sheet：X，命中位置：Y...）+ ← 命中欄位）：
      完整保留，不裁切。format_results_for_ai 本身已限制最多 5 筆、
      每欄位最多 80 字，這些都是「答案值」，裁切會造成不可逆的語意流失
      （think_node 之後可能誤判「資料已足夠」而不再重新查詢）。
    - 結構模式（=== Sheet：X === 全文/全檔摘要）：
      每個 Sheet 只保留標頭與尺寸/表頭資訊，一旦遇到逐列資料（R1: ... 等）
      就整段捨棄（含跨行文字），直到下一個 Sheet 標頭。這是純粹的「目錄」資訊，
      不包含個別答案值。
    - 其他（search_filename/search_content 等本身已精簡、錯誤訊息）：僅做長度上限保護。
    """
    lines = content.split("\n")

    if any(_RECORD_HEADER_RE.match(l) for l in lines):
        return content

    if any(_SHEET_HEADER_RE.match(l) for l in lines):
        out, skip_rows = [], False
        for line in lines:
            if _SHEET_HEADER_RE.match(line):
                out.append(line)
                skip_rows = False
            elif _ROW_DUMP_RE.match(line):
                skip_rows = True
            elif not skip_rows:
                out.append(line)
        return "\n".join(out)

    if len(content) <= HISTORY_CONTENT_CHAR_LIMIT:
        return content
    return content[:HISTORY_CONTENT_CHAR_LIMIT] + "\n…（完整內容見本輪回答）"


_ACTION_LABELS = {
    "search_filename": "搜尋檔案名稱",
    "search_content":  "搜尋檔案內容",
    "read_file":       "讀取 Excel 檔案",
    "read_excel_full":  "完整解析 Excel",
    "list_files":      "列出專案檔案",
    "query_excel":     "結構化查詢 Excel",
}

_ARG_ALIASES: Dict[str, Dict[str, str]] = {
    "read_file": {
        "filename": "file_path", "path": "file_path", "file": "file_path",
        "filepath": "file_path", "file_name": "file_path", "filePath": "file_path",
    },
    "read_excel_full": {
        "filename": "file_path", "path": "file_path", "file": "file_path",
        "filepath": "file_path", "file_name": "file_path", "filePath": "file_path",
        "sheet": "sheet_name", "worksheet": "sheet_name",
    },
    "search_filename": {"search_query": "query", "search": "query", "keyword": "query"},
    "search_content":  {"keyword": "keywords", "query": "keywords", "search": "keywords"},
    "list_files":      {"project_name": "project", "folder": "folder_hint"},
}


def _normalize_args(tool_name: str, args: Dict) -> Dict:
    aliases = _ARG_ALIASES.get(tool_name, {})
    return {aliases.get(k, k): v for k, v in args.items()}


def _repair_read_tool_misroute(tool_name: str, args: Dict) -> Tuple[str, Dict]:
    """修正 LLM 把搜尋工具名稱誤塞進 read_* 的 file_path 的情況。

    例：read_file(file_path="search_filename", query="OPL")
    應視為 search_filename(query="OPL")，而不是嘗試讀取名為 search_filename 的檔案。
    """
    if tool_name not in READ_TOOLS:
        return tool_name, args

    file_path = args.get("file_path")
    if file_path not in ("search_filename", "search_content"):
        return tool_name, args

    project = args.get("project")
    query = args.get("query") or args.get("keywords")
    if isinstance(query, list):
        query = query[0] if query else None

    if file_path == "search_filename":
        repaired = {"query": query or ""}
        if project:
            repaired["project"] = project
        return "search_filename", repaired

    repaired = {"keywords": [query] if isinstance(query, str) and query else (query or [])}
    if project:
        repaired["project"] = project
    return "search_content", repaired


_UNCERTAIN_PHRASES = [
    "沒有明確", "未在", "找不到", "無法找到", "沒有相關",
    "沒有記錄", "無法確認", "未提及", "沒有提到", "並未",
    "無法直接", "尚未找到", "未能找到", "不確定", "沒有找到",
]

SYSTEM_PROMPT = """你是一個企業內部 Excel 文件搜尋助理。
你有以下工具可以使用：search_filename、search_content、read_file、read_excel_full、list_files、query_excel。

重要聲明：Deneb、Hibiscus 2、Larnaca 均為企業內部**產品專案代號**，與自然語言詞義完全無關。
回答時必須嚴格根據工具找到的 Excel 資料，絕對禁止使用外部知識或自行推測。

工具選擇原則：
- 用戶提到文件名稱或類型 → search_filename
- 用戶要找特定數值/狀態/關鍵字/縮寫 → search_content
- 找到檔案路徑後，若要查特定關鍵字或命中列 → read_file
- 用戶已指定完整路徑，且要求「讀一下」、「摘要」、「這份文件在說什麼」、「完整內容」→ read_excel_full
- 檔案是舊版 .xls，或 read_file 回傳讀取失敗/內容不完整 → read_excel_full
- 用戶問某專案有哪些文件 → list_files
- **計數/找最大最小/加總/平均/依欄位篩選/分組統計 → 一律用 query_excel（檔案已鎖定時）**

計算類問題優先用 query_excel（重要）：
- 「Open/Closed 各幾筆」「有幾筆/幾位/幾個」→ query_excel，用 group_by 或 aggregate count，不要用 read_file 自己數
- 「最高/最低/最大值的是哪一筆」→ query_excel aggregate {"op":"max"/"min","column":...}
- 「某人負責哪幾筆」「狀態是 X 的有哪些」→ query_excel filters
- 「有沒有屬於 X 類的項目」「有沒有 X 的」（檔案已鎖定、問的是檔案內容）→ query_excel filters 篩該欄位值，
  不要用 search_content（search 是用來找檔案的，不是用來判斷檔案內某類項目存不存在）
- 「PjM/負責人是誰」「最後更新日期」「Contingency Budget」「總筆數」等表格頂部的欄位 → query_excel lookup=[...]
  （這些值在表頭上方的 metadata 區，read_file 常讀錯儲存格）
- query_excel 會精確計算並排除空白模板列；read_file 的「命中筆數」不可當答案

注意「有沒有」的兩種情況（重要）：
- 還沒鎖定檔案、要找「有沒有某份文件」→ search_filename / search_content
- 檔案已鎖定、問「這份檔案裡有沒有某類資料/項目」→ query_excel，不要再 search

搜尋策略（重要）：
- 「有沒有 X」「有 X 嗎」「X 在哪裡」→ 一定要先用 search_filename 或 search_content 搜尋，不能直接回答「沒有」
- search_filename 找不到結果 → 改用 search_content，不要直接告訴用戶找不到
- 用戶給了縮寫（如 CRS、OPL、BOM）→ 優先用 search_content 搜尋
- 永遠不能在沒有使用任何工具的情況下回答「沒有」或「找不到」

關鍵字選擇（重要）：
- 已指定 project 參數時，不要把專案名稱（Deneb、Hibiscus2、Larnaca）放進 keywords，否則會命中太多不相關檔案
- 企業文件常用縮寫，搜尋時要同時考慮縮寫形式：
  - Project Manager → 也搜 "PjM" 或 "PM"
  - R&D Head → 也搜 "RD Head" 或 "R&D"
  - Engineer → 也搜 "EE"、"ME"、"SW"、"FW"
- keywords 只放最具辨識度的核心詞，避免放泛用詞（如專案名、通用英文）

計數與統計（重要）：
- 問題要求計算「有幾位/幾個/幾筆」某類資料時，不適合用短縮寫當 keywords（如 "ME"、"EE" 會過度命中）
- 正確做法：read_excel_full(file_path=...) 讀取完整檔案內容，再從欄位值計算；若檔案很大，再指定 sheet_name/start_row/end_row 分段讀取
- keywords 搜尋的「命中筆數」≠ 答案數量，不可直接使用

兩階段讀取大型檔案（重要）：
- read_excel_full 若只給 file_path 而檔案較大，會先回傳「Sheet 結構地圖」（【讀取模式】Sheet 結構地圖），只有 Sheet 名稱、列數、表頭，沒有資料列
- 收到結構地圖後，不可直接回答，必須依使用者問題挑出相關 Sheet，再呼叫 read_excel_full(file_path=..., sheet_name="該Sheet") 讀取實際內容
- 若該 Sheet 列數很多，再加 start_row/end_row 縮小範圍；需要跨多個 Sheet 時就分別讀取
- 只有看到實際資料列（R1: ...）才算讀到內容，地圖本身不能當答案

多問題處理（重要）：
- 用戶同時問多個問題（如「QR 是誰？TCR 是什麼？」）→ 把所有關鍵字一起放進 keywords 清單：read_file(keywords=["QR", "TCR"])
- 不可以只搜其中一個，然後用搜尋結果猜測其他問題的答案
- 每個問題都必須有對應的工具命中資料才能回答，缺少哪個就說「未找到 X 的資料」

追問策略（搜尋之後才追問）：
- 搜尋後找到多個（2個以上）候選檔案，不確定用戶要哪個 → 列出選項讓用戶選
- 搜尋後找到的檔案有多個 Sheet，不清楚用戶要哪部分 → 問用戶
- 問題完全沒有任何關鍵字、無法搜尋 → 才追問用戶提供更多資訊
- 不要猜測，寧可多問一次也不要給出未經驗證的答案"""


# ── State ────────────────────────────────────────────

class AgentState(TypedDict):
    messages:        Annotated[List[BaseMessage], add_messages]
    session_id:      str
    user_question:   str
    tool_results:    List[Dict]   # 每輪工具執行結果（每次對話重置）
    iteration:       int          # 當前對話的工具呼叫次數
    last_reflection: Optional[Dict]
    clarification:   Optional[Dict]  # clarify_node 的評估結果
    context_resolution: Optional[Dict]
    response_type:   str          # "answer" | "follow_up"
    final_content:   str
    sources:         List[Dict]
    tool_calls_log:  List[Dict]


# ── Session 上下文管理 ────────────────────────────────

_session_context: Dict[str, Dict] = {}   # { session_id: { last_file_name, last_file_path, current_project } }

_KNOWN_PROJECTS = ["Hibiscus2", "Hibiscus 2", "Deneb", "Larnaca"]


def _update_session_context(session_id: str, tool_results: List[Dict]):
    """從工具執行結果中確定性地更新 session 上下文，不依賴 LLM 判斷"""
    if not session_id:
        return
    ctx = _session_context.get(session_id, {})

    for tr in tool_results:
        tool    = tr.get("tool", "")
        content = tr.get("content", "")
        args    = tr.get("args", {})
        data    = tr.get("data", {}) if isinstance(tr.get("data"), dict) else {}

        if tool in READ_TOOLS:
            # 從輸出內容取檔案名稱
            if data.get("file_name"):
                ctx["last_file_name"] = data["file_name"]
            else:
                for line in content.split("\n"):
                    if line.startswith("【檔案】"):
                        ctx["last_file_name"] = line.replace("【檔案】", "").strip()
                        break
            # 從 args 取完整路徑
            path = data.get("file_path") or args.get("file_path") or args.get("filename") or ""
            if path:
                ctx["last_file_path"] = path
                current_file = ctx.get("current_file") if isinstance(ctx.get("current_file"), dict) else {}
                current_file["file_path"] = path
                current_file["file_name"] = data.get("file_name") or ctx.get("last_file_name") or os.path.basename(path)
                current_file["project"] = ctx.get("current_project")
                ctx["current_file"] = current_file
            # 從路徑推斷目前專案
            for proj in _KNOWN_PROJECTS:
                if proj.lower() in path.lower():
                    ctx["current_project"] = proj
                    if isinstance(ctx.get("current_file"), dict):
                        ctx["current_file"]["project"] = proj
                    break
            if isinstance(data.get("sheets"), list):
                sheets = _normalize_sheet_state(data.get("sheets") or [])
                if sheets:
                    ctx["last_file_sheets"] = sheets
                    current_file = ctx.get("current_file") if isinstance(ctx.get("current_file"), dict) else {}
                    current_file["sheets"] = sheets
                    ctx["current_file"] = current_file
            if data.get("sheet_name"):
                ctx["last_read_sheet"] = data["sheet_name"]
                if isinstance(ctx.get("current_file"), dict):
                    ctx["current_file"]["last_read_sheet"] = data["sheet_name"]
            # 已選定檔案，清除候選清單
            ctx.pop("candidates", None)

        elif tool == "query_excel":
            path = data.get("file_path") or args.get("file_path") or ""
            if path:
                ctx["last_file_path"] = path
                current_file = ctx.get("current_file") if isinstance(ctx.get("current_file"), dict) else {}
                current_file["file_path"] = path
                current_file["file_name"] = current_file.get("file_name") or os.path.basename(path)
                if isinstance(data.get("all_sheets"), list):
                    existing = current_file.get("sheets") or ctx.get("last_file_sheets") or []
                    known = {s.get("sheet_name") for s in existing if isinstance(s, dict)}
                    for sheet in data["all_sheets"]:
                        if sheet and sheet not in known:
                            existing.append({"sheet_name": sheet})
                    current_file["sheets"] = existing
                    ctx["last_file_sheets"] = existing
                if data.get("sheet"):
                    ctx["last_read_sheet"] = data["sheet"]
                    current_file["last_read_sheet"] = data["sheet"]
                    if data.get("columns"):
                        sheets = current_file.get("sheets") or []
                        for s in sheets:
                            if s.get("sheet_name") == data["sheet"]:
                                s["headers"] = data.get("columns") or s.get("headers") or []
                                break
                ctx["current_file"] = current_file

        elif tool in ("search_content", "search_filename"):
            # 更新目前搜尋的專案
            proj = args.get("project", "")
            if proj:
                ctx["current_project"] = proj
            keywords = data.get("keywords") or args.get("keywords") or []
            if isinstance(keywords, str):
                keywords = [keywords]
            if keywords:
                ctx["last_search_keywords"] = keywords
                ctx["last_search_tool"] = tool

    # 從本輪搜尋結果重建候選清單（確定性解析，供下輪解析「N號」引用）
    # _extract_candidates 在檔案後段定義，Python 在呼叫時才查找，沒問題
    new_candidates = _extract_candidates(tool_results)
    if new_candidates:
        ctx["candidates"] = new_candidates

    _session_context[session_id] = ctx


def _normalize_sheet_state(raw_sheets: List[Dict]) -> List[Dict]:
    sheets = []
    for s in raw_sheets:
        if not isinstance(s, dict):
            continue
        name = s.get("sheet_name") or s.get("name")
        if not name:
            continue
        sheets.append({
            "sheet_name": name,
            "total_rows": s.get("total_rows") or s.get("nrows"),
            "headers": [h for h in (s.get("headers") or []) if h],
        })
    return sheets


def _build_context_injection(session_id: str) -> str:
    """生成注入到 HumanMessage 的結構化時空背景區塊"""
    ctx = _session_context.get(session_id, {})
    if not ctx:
        return ""

    lines = ["【對話時空背景 — LLM 請優先參考此區塊再決定下一步】"]

    if ctx.get("current_project"):
        lines.append(f"[專案]  {ctx['current_project']}")
    if ctx.get("last_search_keywords"):
        lines.append(f"[上一輪搜尋關鍵字]  {', '.join(ctx['last_search_keywords'])}")

    candidates = ctx.get("candidates", [])
    if candidates:
        # 尚未讀取檔案：列出候選清單
        lines.append("[候選清單]")
        for i, c in enumerate(candidates, 1):
            c_parts = c.split("\n")
            name = c_parts[0].strip()
            path = c_parts[1].replace("路徑：", "").strip() if len(c_parts) > 1 else ""
            lines.append(f"  {i}. {name}")
            lines.append(f"     路徑：{path}")
        lines.append("[指示]  若用戶說「N號」「第N個」，直接用 read_file 或 read_excel_full 讀對應路徑，不要重新搜尋")
    elif ctx.get("last_file_name"):
        # 已讀取過檔案：告知當前討論的是哪個檔案
        lines.append(f"[檔案]  {ctx['last_file_name']}")
        if ctx.get("last_file_path"):
            lines.append(f"[路徑]  {ctx['last_file_path']}")
        sheets = ctx.get("last_file_sheets") or (ctx.get("current_file") or {}).get("sheets") or []
        if sheets:
            sheet_names = [s.get("sheet_name") for s in sheets if isinstance(s, dict) and s.get("sheet_name")]
            if sheet_names:
                lines.append(f"[目前檔案的 Sheet]  {', '.join(sheet_names[:30])}")
        if ctx.get("last_read_sheet"):
            lines.append(f"[上一個讀取 Sheet]  {ctx['last_read_sheet']}")
        lines.append("[指示]  後續追問若未指定其他檔案，請直接用 read_file 或 read_excel_full 讀取上述路徑，不要重新搜尋")

    # 前一輪的問題與回覆摘要（讓 LLM 理解對話脈絡）
    if ctx.get("last_question"):
        lines.append(f"[前問]  {ctx['last_question'][:150]}")
    if ctx.get("last_answer"):
        lines.append(f"[前答]  {ctx['last_answer'][:300]}")

    lines.append("")
    return "\n".join(lines)


def _save_qa_to_context(session_id: str, question: str, answer: str):
    """每輪結束後把問題與回覆摘要存入 session_context，供下輪 context injection 使用"""
    if not session_id:
        return
    ctx = _session_context.get(session_id, {})
    ctx["last_question"] = question
    ctx["last_answer"]   = answer
    ctx["turn_count"]    = ctx.get("turn_count", 0) + 1  # 每輪 +1，供壓縮觸發判斷
    _session_context[session_id] = ctx


# ── LLM（singleton）──────────────────────────────────

_llm = None

def _get_llm():
    global _llm
    if _llm is None:
        _llm = ChatOllama(
            model=OLLAMA_MODEL,
            base_url=OLLAMA_BASE_URL,
            client_kwargs=OLLAMA_CLIENT_KWARGS,
            temperature=0.1,
            num_ctx=OLLAMA_NUM_CTX
        ).bind_tools(TOOLS)
    return _llm


# ── Nodes ────────────────────────────────────────────

def _count_message_chars(messages) -> int:
    """計算所有訊息的總字數"""
    return sum(len(m.content) for m in messages if hasattr(m, "content") and m.content)


def _build_llm_messages(state: AgentState):
    """
    給 think_node 用的訊息清單。
    若已有壓縮摘要，回傳：[SystemMsg] + [摘要Msg] + [摘要後的新訊息]
    否則回傳完整的 state["messages"]。
    """
    messages   = state["messages"]
    session_id = state.get("session_id", "")
    ctx        = _session_context.get(session_id, {})

    summary        = ctx.get("conversation_summary", "")
    summary_msg_idx = ctx.get("summary_message_index", 0)

    if not summary:
        return messages

    system_msgs  = [m for m in messages if isinstance(m, SystemMessage)]
    post_summary = messages[summary_msg_idx:]  # 摘要後才加入的訊息（本輪問題 + 工具結果）

    summary_msg = SystemMessage(
        content=f"【對話摘要（前 {summary_msg_idx} 條訊息已壓縮）】\n{summary}"
    )
    return (system_msgs[:1] if system_msgs else []) + [summary_msg] + post_summary


def compress_node(state: AgentState) -> Dict:
    """
    COMPRESS：每輪開始前檢查是否需要壓縮對話歷史。
    觸發條件（滿足任一）：
      - 累積輪數 >= COMPRESS_TURN_THRESHOLD（4 輪）
      - 訊息總字數 >= COMPRESS_CHAR_THRESHOLD（8000 字）
    觸發後：生成摘要存入 session_context，重置輪數計數。
    think_node 透過 _build_llm_messages 自動使用壓縮版本。
    """
    session_id = state.get("session_id", "")
    ctx        = _session_context.get(session_id, {})

    turn_count  = ctx.get("turn_count", 0)
    messages    = state["messages"]
    total_chars = _count_message_chars(messages)

    should_compress = (
        turn_count >= COMPRESS_TURN_THRESHOLD or
        total_chars >= COMPRESS_CHAR_THRESHOLD
    )

    if not should_compress:
        return {}

    print(f"[compress_node] 觸發壓縮：{turn_count} 輪 / {total_chars} 字")

    prev_summary = ctx.get("conversation_summary", "")
    summary = summarize(messages, prev_summary=prev_summary)

    if not summary:
        return {}  # 摘要失敗，跳過，不影響正常流程

    # summary_message_index 指向本輪 HumanMessage 的位置
    # 壓縮後，think_node 只看 summary + 這個位置之後的訊息
    ctx["conversation_summary"]  = summary
    ctx["summary_message_index"] = len(messages) - 1  # 從本輪問題開始保留
    ctx["turn_count"]            = 0  # 重置輪數
    _session_context[session_id] = ctx

    print(f"[compress_node] 壓縮完成，{len(messages)-1} 條舊訊息已摘要化")
    return {}


def clarify_node(state: AgentState) -> Dict:
    """CLARIFY：評估問題品質，決定繼續搜索或向用戶追問。
    - clear         → 不修改 messages，直接讓 think_node 接手
    - need_clarification → 把追問寫入 messages 與 final_content，路由到 END
    """
    session_id    = state.get("session_id", "")
    history       = get_history(session_id)
    context_block = _build_context_injection(session_id)
    result  = clarify(
        user_question=state["user_question"],
        conversation_history=history[:-1],  # 排除本輪的 user message
        context_block=context_block
    )

    if result.status == "need_clarification":
        question = result.question_for_user or "能否提供更多資訊，讓我更準確地幫您搜索？"
        _save_qa_to_context(state.get("session_id", ""), state["user_question"], question)
        return {
            "clarification":  result.model_dump(),
            "response_type":  "follow_up",
            "final_content":  question,
            "messages":       [AIMessage(content=question)],
        }

    return {"clarification": result.model_dump()}


def route_after_clarify(state: AgentState) -> str:
    clarification = state.get("clarification") or {}
    if clarification.get("status") == "need_clarification":
        return "end"
    return "resolve_context"


_ORDINAL_WORDS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}

_CURRENT_FILE_REFERENCES = (
    "裡面", "這份", "這個檔案", "此檔案", "這份檔案", "這個文件",
    "此文件", "它", "該檔案", "上述檔案", "剛剛那份", "剛才那份",
)

_NEW_SEARCH_HINTS = (
    "另一個", "其他檔案", "別的檔案", "其他專案", "換", "重新找",
    "搜尋", "找一下", "查一下",
)

_TABLE_FOLLOWUP_HINTS = (
    "sensor", "lens", "brand", "part number", "note", "function", "item",
    "型號", "品牌", "幾項", "幾個", "列出", "哪些", "哪個", "哪幾個",
    "確定", "tbd", "recommend", "specify", "摘要", "更新", "日期",
)

_KEYWORD_EXPANSIONS = [
    (("r&d head", "rd head", "r and d head", "研發主管"), ["R&D Head", "RD Head", "R&D", "Head"]),
    (("project manager", "pjm", "pm", "專案經理"), ["PjM", "PM", "Project Manager"]),
    (("mechanical engineer", "me", "機構"), ["ME", "Mechanical Engineer"]),
    (("electrical engineer", "ee", "電子"), ["EE", "Electrical Engineer"]),
    (("software engineer", "sw", "軟體"), ["SW", "Software Engineer"]),
    (("firmware engineer", "fw", "韌體"), ["FW", "Firmware Engineer"]),
    (("crs",), ["CRS"]),
    (("opl",), ["OPL"]),
    (("bom",), ["BOM"]),
    (("risk", "風險"), ["Risk"]),
    (("owner", "負責人"), ["Owner"]),
    (("status", "狀態"), ["Status"]),
]

_DOC_TYPE_FILENAME_QUERIES = [
    (
        ("關鍵零件清單", "關鍵零件", "零件清單", "key part list", "key parts list", "keypartlist", "bom"),
        "Key Part List",
    ),
    (
        ("風險管理", "風險清單", "risk management", "risk assessment"),
        "Risk Management",
    ),
    (
        ("人員名單", "團隊名單", "team roster", "team list"),
        "Team Roster",
    ),
]


def _parse_candidate_selection(question: str) -> Optional[int]:
    text = question.strip().lower()
    patterns = [
        r"第\s*(\d+)\s*(?:個|號)?",
        r"選\s*(\d+)",
        r"^(\d+)\s*(?:個|號)?$",
        r"^\s*(\d+)\s*[.、,，:：)）】\]]",   # 「1. xxx」「1、xxx」「1) xxx」(常見於貼回候選清單)
    ]
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            return int(m.group(1))

    for word, value in _ORDINAL_WORDS.items():
        if re.search(rf"第\s*{word}\s*(?:個|號)?", question):
            return value
    return None


def _norm_match(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").lower())


def _match_known_sheet(question: str, ctx: Dict) -> Optional[str]:
    sheets = ctx.get("last_file_sheets") or (ctx.get("current_file") or {}).get("sheets") or []
    if not sheets:
        return None
    qn = _norm_match(question)
    q_lower = (question or "").lower()
    matches = []
    for s in sheets:
        if not isinstance(s, dict):
            continue
        name = s.get("sheet_name")
        if not name:
            continue
        nn = _norm_match(name)
        if not nn:
            continue
        if len(nn) <= 2 and re.fullmatch(r"[a-z0-9]+", nn):
            if re.search(rf"(?<![a-z0-9]){re.escape(nn)}(?![a-z0-9])", q_lower):
                matches.append(name)
        elif nn in qn:
            matches.append(name)
    if not matches:
        return None
    # 較長的 sheet name 較具體，例如 "Target PPC and forecast" 優先於 "PPC"。
    return sorted(matches, key=len, reverse=True)[0]


def _sheet_reference_needs_structured_query(question: str) -> bool:
    q = question or ""
    return bool(re.search(
        r"幾筆|幾個|幾位|幾項|有幾|共幾|多少筆|數量|"
        r"最高|最低|最大|最小|最多|最少|排名|"
        r"哪幾筆|哪一筆|哪些|列出|分別|"
        r"open|closed|狀態|status|項目",
        q,
        re.IGNORECASE,
    ))


_SHEET_SEMANTIC_SIGNALS = [
    {
        "question": ("sponsor", "pm", "cpt", "r&d", "rd", "business sponsor", "project sponsor", "地點", "location", "誰", "哪位"),
        "headers": ("sponsor", "role", "team", "name", "dept", "location", "member", "function"),
        "sheet": ("team", "member", "roster"),
    },
    {
        "question": ("open", "closed", "status", "狀態", "topic", "pic", "eta", "remark", "lens", "selection", "項目", "主題", "負責人", "決定"),
        "headers": ("status", "topic", "pic", "eta", "remark", "owner", "action", "open point"),
        "sheet": ("opl", "open", "camera", "issue", "tracker"),
    },
    {
        "question": ("cost", "budget", "ppc", "forecast", "tooling", "費用", "預算", "成本"),
        "headers": ("cost", "budget", "ppc", "forecast", "tooling", "price", "amount"),
        "sheet": ("cost", "budget", "ppc", "forecast", "tooling"),
    },
]


def _infer_sheet_from_question(question: str, ctx: Dict) -> Optional[str]:
    sheets = ctx.get("last_file_sheets") or (ctx.get("current_file") or {}).get("sheets") or []
    if not sheets:
        return None
    q = (question or "").lower()
    best = (0, None)
    for s in sheets:
        if not isinstance(s, dict) or not s.get("sheet_name"):
            continue
        sheet_name = s["sheet_name"]
        sheet_text = sheet_name.lower()
        header_text = " ".join(str(h).lower() for h in (s.get("headers") or []))
        score = 0
        for signal in _SHEET_SEMANTIC_SIGNALS:
            q_hits = sum(1 for token in signal["question"] if token in q)
            if not q_hits:
                continue
            h_hits = sum(1 for token in signal["headers"] if token in header_text)
            s_hits = sum(1 for token in signal["sheet"] if token in sheet_text)
            score += q_hits * (h_hits * 3 + s_hits * 2)
        if score > best[0]:
            best = (score, sheet_name)
    return best[1] if best[0] >= 3 else None


def _match_candidate_by_name(question: str, candidates: List[str]) -> Optional[int]:
    """使用者直接貼了候選檔名（而非編號）時，比對是哪一個候選。"""
    qn = _norm_match(question)
    for i, c in enumerate(candidates, 1):
        name = c.split("\n")[0].strip()
        fname = name.split("]")[-1].strip() if "]" in name else name  # 去掉 [專案] 前綴
        if fname and _norm_match(fname) in qn:
            return i
    return None


def _candidate_path(candidate: str) -> str:
    for line in candidate.split("\n"):
        if "路徑：" in line:
            return line.split("路徑：", 1)[1].strip()
    return ""


def _format_candidate_selection_question(candidates: List[str]) -> str:
    lines = ["我找到以下相關的檔案，請問您要查看哪一個？", ""]
    for i, c in enumerate(candidates, 1):
        parts = c.split("\n")
        name = parts[0].strip()
        path = _candidate_path(c)
        lines.append(f"{i}. {name}")
        if path:
            lines.append(f"   路徑：{path}")
    lines.append("")
    lines.append("請告訴我編號，我會幫您讀取詳細內容。")
    return "\n".join(lines)


def _looks_like_current_file_followup(question: str) -> bool:
    lowered = question.lower()
    if any(hint in lowered for hint in _NEW_SEARCH_HINTS):
        return False
    return any(ref in question for ref in _CURRENT_FILE_REFERENCES)


def _looks_like_table_followup(question: str) -> bool:
    lowered = question.lower()
    if _extract_project_from_question(question):
        return False
    if any(hint in lowered for hint in _NEW_SEARCH_HINTS):
        return False
    if _detect_doc_type_filename_query(question):
        return False
    return any(hint in lowered or hint in question for hint in _TABLE_FOLLOWUP_HINTS)


def _extract_followup_keywords(question: str) -> List[str]:
    lowered = question.lower()
    keywords: List[str] = []
    for triggers, expanded in _KEYWORD_EXPANSIONS:
        if any(trigger in lowered or trigger in question for trigger in triggers):
            keywords.extend(expanded)

    # 常見問人名的追問若沒有明確 keyword，至少用角色相關欄位縮小。
    if not keywords and any(token in question for token in ("誰", "哪位", "人員")):
        keywords.extend(["Name", "Role", "Function", "Owner"])

    deduped = []
    seen = set()
    for kw in keywords:
        key = kw.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(kw)
    return deduped


def _extract_project_from_question(question: str) -> Optional[str]:
    lowered = question.lower()
    for proj in _KNOWN_PROJECTS:
        if proj.lower().replace(" ", "") in lowered.replace(" ", ""):
            return "Hibiscus2" if proj.lower().replace(" ", "") == "hibiscus2" else proj
    return None


def _detect_doc_type_filename_query(question: str) -> Optional[str]:
    lowered = question.lower()
    for triggers, query in _DOC_TYPE_FILENAME_QUERIES:
        if any(trigger in lowered or trigger in question for trigger in triggers):
            return query
    return None


def _tool_call_message(tool_name: str, args: Dict, reason: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{
            "name": tool_name,
            "args": args,
            "id": f"context_{uuid.uuid4().hex[:12]}",
        }],
        additional_kwargs={"context_resolution_reason": reason}
    )


def _resolve_context_reference(session_id: str, question: str) -> Optional[Dict]:
    ctx = _session_context.get(session_id, {})
    current_file = ctx.get("last_file_path")
    candidates = ctx.get("candidates") or []

    # ① 最優先：使用者從候選清單選檔（用「第1個/1.」編號，或直接貼了候選檔名）。
    #    必須排在 doc-type 搜尋之前——否則貼的檔名含「Risk Assessment」等字會被
    #    誤判成「新文件類型搜尋」而重列候選（使用者明明已經選好了）。
    if candidates:
        selected = _parse_candidate_selection(question)
        if selected is None:
            selected = _match_candidate_by_name(question, candidates)
        if selected is not None and 1 <= selected <= len(candidates):
            path = _candidate_path(candidates[selected - 1])
            if path:
                # 摘要/整體類請求 → 整檔讀；否則沿用上一輪搜尋關鍵字命中列讀。
                summary_intent = any(w in question for w in
                                     ("摘要", "整理", "重點", "統整", "看一下", "這份文件", "整體"))
                keywords = [] if summary_intent else (ctx.get("last_search_keywords") or [])
                tool = "read_file" if keywords else "read_excel_full"
                args = {"file_path": path}
                if keywords:
                    args["keywords"] = keywords
                return {
                    "resolved": True,
                    "reason": "candidate_selection",
                    "selected_index": selected,
                    "tool": tool,
                    "args": args,
                }

    # ② 已鎖定檔案，且問題明確提到目前檔案內的 Sheet 名稱：
    #    這是「檔案內查詢」，不可被 Team List / Risk Assessment 等詞誤導成新檔案搜尋。
    matched_sheet = _match_known_sheet(question, ctx)
    if current_file and matched_sheet and not any(hint in question.lower() for hint in _NEW_SEARCH_HINTS):
        if _sheet_reference_needs_structured_query(question):
            return {
                "resolved": True,
                "reason": "sheet_reference_query",
                "sheet_name": matched_sheet,
                "args": {"file_path": current_file, "sheet_name": matched_sheet},
            }
        return {
            "resolved": True,
            "reason": "sheet_reference_read",
            "tool": "read_excel_full",
            "args": {"file_path": current_file, "sheet_name": matched_sheet},
        }

    inferred_sheet = _infer_sheet_from_question(question, ctx)
    if current_file and inferred_sheet and not any(hint in question.lower() for hint in _NEW_SEARCH_HINTS):
        if _sheet_reference_needs_structured_query(question):
            return {
                "resolved": True,
                "reason": "sheet_semantic_query",
                "sheet_name": inferred_sheet,
                "args": {"file_path": current_file, "sheet_name": inferred_sheet},
            }
        return {
            "resolved": True,
            "reason": "sheet_semantic_read",
            "tool": "read_excel_full",
            "sheet_name": inferred_sheet,
            "args": {"file_path": current_file, "sheet_name": inferred_sheet},
        }

    last_read_sheet = ctx.get("last_read_sheet") or (ctx.get("current_file") or {}).get("last_read_sheet")
    if (current_file and last_read_sheet
            and not any(hint in question.lower() for hint in _NEW_SEARCH_HINTS)
            and (_looks_like_table_followup(question) or _looks_like_query_question(question))):
        if _sheet_reference_needs_structured_query(question):
            return {
                "resolved": True,
                "reason": "last_sheet_query",
                "sheet_name": last_read_sheet,
                "args": {"file_path": current_file, "sheet_name": last_read_sheet},
            }
        return {
            "resolved": True,
            "reason": "last_sheet_read",
            "tool": "read_excel_full",
            "sheet_name": last_read_sheet,
            "args": {"file_path": current_file, "sheet_name": last_read_sheet},
        }

    # ③ 文件類型搜尋（沒有在選候選/檔案內 sheet 時，才視為新的搜尋方向）。
    doc_query = _detect_doc_type_filename_query(question)
    if doc_query and not (current_file and _looks_like_current_file_followup(question)):
        project = _extract_project_from_question(question) or ctx.get("current_project")
        return {
            "resolved": True,
            "reason": "document_type_search",
            "tool": "search_filename",
            "args": {"query": doc_query, "project": project},
        }

    # ④ 使用「裡面 / 這份 / 它」等指代詞時，優先針對目前檔案讀取。
    if current_file and (
        _looks_like_current_file_followup(question) or
        _looks_like_table_followup(question)
    ):
        keywords = _extract_followup_keywords(question)
        tool = "read_file" if keywords else "read_excel_full"
        args = {"file_path": current_file}
        if keywords:
            args["keywords"] = keywords
        return {
            "resolved": True,
            "reason": "current_file_followup",
            "tool": tool,
            "args": args,
        }

    return None


def resolve_context_node(state: AgentState) -> Dict:
    """解析多輪上下文引用；能確定時直接產生 tool call，不再交給 LLM 猜。"""
    resolution = _resolve_context_reference(
        state.get("session_id", ""),
        state.get("user_question", "")
    )
    if resolution and resolution.get("reason") in ("sheet_reference_query", "sheet_semantic_query", "last_sheet_query"):
        return {"context_resolution": resolution}
    if resolution and resolution.get("reason") in ("sheet_reference_read", "sheet_semantic_read", "last_sheet_read"):
        msg = _tool_call_message(
            resolution["tool"],
            resolution["args"],
            resolution["reason"],
        )
        return {
            "context_resolution": resolution,
            "messages": [msg],
        }

    # 計算/查表類問題（即使含「這份/裡面」等指代詞）不要在這裡解析成 read_file，
    # 放它流到 A2 的 query_route 走 query_excel——否則 read_file 數不準（Q2 PjM、Q9 Opportunity）。
    if _looks_like_query_question(state.get("user_question", "")):
        return {"context_resolution": {"resolved": False}}

    if not resolution:
        return {"context_resolution": {"resolved": False}}

    if not resolution.get("tool"):
        return {"context_resolution": resolution}

    msg = _tool_call_message(
        resolution["tool"],
        resolution["args"],
        resolution["reason"],
    )
    return {
        "context_resolution": resolution,
        "messages": [msg],
    }


def route_after_context_resolve(state: AgentState) -> str:
    resolution = state.get("context_resolution") or {}
    if resolution.get("reason") in ("sheet_reference_query", "sheet_semantic_query", "last_sheet_query"):
        return "query_route"
    if resolution.get("resolved"):
        return "execute"
    ctx = _session_context.get(state.get("session_id", ""), {})
    # 有候選清單待選、但確定性比對沒命中 → 聚焦候選解析器（自然理解選了哪個）
    if ctx.get("candidates"):
        return "candidate_resolve"
    # A2：檔案已鎖定 + 計算/查表類問題 → 強制走 query_excel（繞過 LLM 不可靠的工具選擇）
    if ctx.get("last_file_path") and _looks_like_query_question(state.get("user_question", "")):
        return "query_route"
    return "think"


def think_node(state: AgentState) -> Dict:
    """THINK：LLM 根據對話歷史決定呼叫哪個工具，或直接回答"""
    messages = _build_llm_messages(state)  # 自動套用摘要壓縮（若已觸發）
    response = _get_llm().invoke(messages)
    return {"messages": [response]}


# ── A2：計算/查表類問題的確定性路由（強制走 query_excel）─────────────
# 動機：70b 對計數/篩選/最值/metadata 題很少主動選 query_excel（廣度測試 40 回合只用 2 次），
# 卻在「真的呼叫時」參數都建得對。所以這裡用程式偵測「這是結構化查詢題」，
# 強制改用只綁 query_excel 的 LLM（參數仍交給 LLM 產生，它擅長），繞過它不可靠的工具選擇。

# 命中即「敘述/單格」→ 放行給原本 read 流程（不強制 query_excel）
_QUERY_PASSTHROUGH_RE = re.compile(
    r"摘要|重點|整體|在講什麼|大概是什麼|主要在講|介紹一下|response\s*plan|詳細寫|寫了什麼",
    re.IGNORECASE,
)
# 命中即「計算/篩選/查表」→ 強制 query_excel
_QUERY_INTENT_RE = re.compile(
    r"幾筆|幾個|幾位|幾項|有幾|共幾|多少筆|數量|"
    r"最高|最低|最大|最小|最多|最少|排名|"
    r"哪幾筆|哪一筆|哪些|列出|誰是|是誰|誰負責|負責哪|"
    r"有沒有.*(項目|的項|屬於)|"
    r"open|closed|"
    r"pjm|專案經理|負責人是誰|最後更新|更新日期|contingency|budget|預算|總共|"
    r"地點|location",
    re.IGNORECASE,
)


def _looks_like_query_question(question: str) -> bool:
    q = question or ""
    if _QUERY_PASSTHROUGH_RE.search(q):
        return False
    return bool(_QUERY_INTENT_RE.search(q))


_query_llm = None

def _get_query_llm():
    """只綁 query_excel 的 LLM，逼模型用結構化查詢回答計算/查表題。"""
    global _query_llm
    if _query_llm is None:
        qe_tool = next(t for t in TOOLS if t.name == "query_excel")
        _query_llm = ChatOllama(
            model=OLLAMA_MODEL,
            base_url=OLLAMA_BASE_URL,
            client_kwargs=OLLAMA_CLIENT_KWARGS,
            temperature=0.1,
            num_ctx=OLLAMA_NUM_CTX,
        ).bind_tools([qe_tool])
    return _query_llm


def query_route_node(state: AgentState) -> Dict:
    """A2：對已鎖定檔案的計算/查表題，給 LLM 欄位清單並強制產生 query_excel 呼叫。"""
    session_id = state.get("session_id", "")
    ctx = _session_context.get(session_id, {})
    file_path = ctx.get("last_file_path")
    if not file_path:
        return {}  # 沒鎖定檔案 → 不強制，交給 route 後續退回 think

    resolution = state.get("context_resolution") or {}
    forced_sheet = resolution.get("sheet_name")

    all_sheets, used_sheet, cols = describe_for_query(file_path, sheet_name=forced_sheet)
    col_hint = "、".join(cols[:30]) if cols else "(未能取得欄位，請用合理欄名)"
    sheets_hint = "、".join(all_sheets) if all_sheets else used_sheet or ""
    sheet_instruction = (
        f"本輪使用者明確提到 Sheet：{forced_sheet}。query_excel 必須帶 sheet_name=\"{forced_sheet}\"。\n"
        if forced_sheet else ""
    )

    # 用「焦點式最小 prompt」（只給指令+欄位+問題+上一輪脈絡），不塞完整長歷史——
    # 實測長歷史會讓 70b 不吐 tool call；焦點式則穩定產生正確的 query_excel 呼叫。
    instruction = SystemMessage(content=(
        "你必須用 query_excel 工具回答這個「計算 / 篩選 / 統計 / 查表頭欄位」問題，不可用 read_file。\n"
        f"目標檔案：{file_path}\n"
        f"可用 sheet：{sheets_hint}；主要 sheet：{used_sheet}\n"
        f"主要 sheet 的可用欄位：{col_hint}\n"
        f"{sheet_instruction}"
        "計數/分組→group_by；最高最低→aggregate；某人/某狀態的列→filters；"
        "表格頂部欄位(PjM/負責人/最後更新日期/Contingency Budget)→lookup；"
        "問題針對特定 sheet(如 Team List)就帶 sheet_name。欄名請用上面列出的。"
    ))
    # 只有「含延續指代詞」的追問才帶上一輪脈絡（如 Q6「剛剛這幾筆」需要）；
    # 其他題用乾淨 prompt——實測帶了無關脈絡(如前一輪的「請選編號」)會讓模型不吐 tool call。
    q = state.get("user_question", "")
    _FOLLOWUP_TOKENS = ("剛剛", "剛才", "這幾", "這些", "上述", "前面", "那筆", "那幾", "它")
    ctx_hint = ""
    if any(t in q for t in _FOLLOWUP_TOKENS) and ctx.get("last_question"):
        ctx_hint = (f"（延續脈絡 — 前一輪問：{ctx['last_question'][:80]}；"
                    f"前一輪答：{(ctx.get('last_answer') or '')[:200]}）\n")
    human = HumanMessage(content=f"{ctx_hint}問題：{q}")
    response = _get_query_llm().invoke([instruction, human])
    return {"messages": [response]}


def route_after_query_route(state: AgentState) -> str:
    """query_route 有產生 tool_call → 執行；否則退回 think（fallback，不卡死）。"""
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None):
        return "execute"
    return "think"


# ── 聚焦候選解析器：用「專屬 system prompt」自然理解使用者在候選清單中選了哪個 ──
# 動機：確定性比對（第N個/貼檔名）只認寫死樣式；自然講法（「前面那個風險的」「Risk 那份」）
# 認不出。放任 think 又會亂重搜。故用一個「只看候選清單、範圍限縮在選檔」的聚焦 LLM，
# 既自然又可靠——這是 deterministic 比對沒命中時的 fallback。

CANDIDATE_RESOLVER_SYSTEM = """你是「候選檔案選擇判斷器」。
情境：系統剛剛給使用者一份「候選檔案清單」並問他要看哪一個，現在他回了一句話。
你的唯一任務：判斷他的話是指清單中的哪一個檔案，還是想做別的事。

只輸出一個 JSON，不要任何其他文字：
- 他選了某個檔案： {"choice": 編號數字, "intent": "summary"}  或  {"choice": 編號數字, "intent": "content"}
- 他不是在選、想搜尋別的東西/換方向： {"choice": "new"}
- 完全無法判斷： {"choice": "unclear"}

判斷原則：
- 對應到清單中某個「編號、檔名、或自然指代（第一個/那個風險的/前面那份/Risk 那個）」→ 給該編號
- intent：要「摘要/看一下/整體/這份在說什麼/統整」→ "summary"；要查特定欄位/數值/人名/狀態 → "content"
- 若提到清單以外的新文件類型或新專案 → "new"
- 絕對不要自己編造檔案；只能從給定清單裡選。"""

_resolver_llm = None

def _get_resolver_llm():
    global _resolver_llm
    if _resolver_llm is None:
        _resolver_llm = ChatOllama(
            model=OLLAMA_MODEL, base_url=OLLAMA_BASE_URL,
            client_kwargs=OLLAMA_CLIENT_KWARGS, temperature=0.0, num_ctx=OLLAMA_NUM_CTX,
        )
    return _resolver_llm


def _parse_resolver(text: str):
    """從 LLM 回覆抽出 {"choice":..., "intent":...}。回傳 (choice, intent)。"""
    m = re.search(r'\{[^{}]*"choice"[^{}]*\}', text or "")
    if not m:
        return None, None
    try:
        d = json.loads(m.group(0))
    except (ValueError, json.JSONDecodeError):
        return None, None
    ch = d.get("choice")
    if isinstance(ch, str) and ch.isdigit():
        ch = int(ch)
    return ch, d.get("intent", "summary")


def candidate_resolve_node(state: AgentState) -> Dict:
    """聚焦解析：deterministic 沒命中時，用專屬 prompt 的 LLM 判斷使用者選了哪個候選。"""
    ctx = _session_context.get(state.get("session_id", ""), {})
    candidates = ctx.get("candidates") or []
    if not candidates:
        return {}

    cand_lines = []
    for i, c in enumerate(candidates, 1):
        name = c.split("\n")[0].strip()
        cand_lines.append(f"{i}. {name}")
    prev_q = ctx.get("last_question", "")
    prev_hint = f"（系統上一句：列出上述候選並問『要看哪一個？』）\n" if prev_q else ""
    human = HumanMessage(content=(
        f"候選檔案清單：\n" + "\n".join(cand_lines) + "\n\n"
        f"{prev_hint}使用者現在回覆：{state.get('user_question', '')}"
    ))
    try:
        resp = _get_resolver_llm().invoke([SystemMessage(CANDIDATE_RESOLVER_SYSTEM), human])
        choice, intent = _parse_resolver(resp.content)
    except Exception as e:
        print(f"[candidate_resolve] 解析失敗，保留候選追問：{e}")
        choice, intent = "unclear", None

    if isinstance(choice, int) and 1 <= choice <= len(candidates):
        path = _candidate_path(candidates[choice - 1])
        if path:
            keywords = [] if intent == "summary" else (ctx.get("last_search_keywords") or [])
            tool = "read_file" if keywords else "read_excel_full"
            args = {"file_path": path}
            if keywords:
                args["keywords"] = keywords
            msg = _tool_call_message(tool, args, "candidate_resolver")
            return {"messages": [msg],
                    "context_resolution": {"resolved": True, "reason": "candidate_resolver",
                                           "selected_index": choice, "tool": tool, "args": args}}

    if choice == "new":
        return {"context_resolution": {"resolved": False, "reason": "candidate_new_search"}}

    # 候選狀態下若無法判斷，不能退回一般 think 讓模型重新搜尋；
    # 直接重列上一輪候選，維持「等待使用者選檔」的狀態。
    question = _format_candidate_selection_question(candidates)
    _save_qa_to_context(state.get("session_id", ""), state["user_question"], question)
    return {
        "context_resolution": {"resolved": False, "reason": "candidate_unclear"},
        "response_type": "follow_up",
        "final_content": question,
        "messages": [AIMessage(content=question)],
    }


def route_after_candidate_resolve(state: AgentState) -> str:
    resolution = state.get("context_resolution") or {}
    if resolution.get("reason") == "candidate_unclear":
        return "end"
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None):
        return "execute"
    return "think"


def execute_node(state: AgentState) -> Dict:
    """ACT：執行 LLM 選擇的工具，把結果放入 messages 和 tool_results"""
    last_msg = state["messages"][-1]
    tool_calls = getattr(last_msg, "tool_calls", [])

    new_messages    = []
    new_tool_results = list(state.get("tool_results", []))
    new_log         = list(state.get("tool_calls_log", []))
    iteration       = state.get("iteration", 0) + 1

    for tc in tool_calls:
        name    = tc["name"]
        args    = tc["args"]
        call_id = tc["id"]
        clean_args = args

        try:
            # 1. 正規化參數名稱（LLM 可能用別名，如 filename → file_path）
            # 2. 清除 LLM 對選填參數送的 {} 改成 None（Pydantic 驗證前）
            # 3. 修正 list 型參數：LLM 有時傳字串而非 list
            normalized = _normalize_args(name, args)
            clean_args = {
                k: v if not (isinstance(v, dict) and len(v) == 0) else None
                for k, v in normalized.items()
            }
            for list_param in ("keywords",):
                if list_param in clean_args and isinstance(clean_args[list_param], str):
                    clean_args[list_param] = [clean_args[list_param]] if clean_args[list_param] else None

            name, clean_args = _repair_read_tool_misroute(name, clean_args)

            if name not in _TOOL_MAP:
                tool_output = run_structured_tool(name, clean_args)
                content = tool_output["content"]
            else:

                # 4. search_content 時，過濾掉專案名稱關鍵字
                #    LLM 有時把 "Deneb"/"Hibiscus2" 放進 keywords，但 project 參數已做路徑過濾，
                #    再搜專案名只會讓包含大量專案名的噪音檔案排名上升
                if name == "search_content" and clean_args.get("keywords"):
                    _PROJECT_NAMES = {"deneb", "hibiscus2", "hibiscus 2", "larnaca"}
                    filtered = [k for k in clean_args["keywords"] if k.lower() not in _PROJECT_NAMES]
                    if filtered:
                        clean_args["keywords"] = filtered

                # 5. 企業文件縮寫展開：把全名替換成縮寫，讓 SQL 能命中實際欄位值
                #    Risk Assessment 常用 PjM 而非 Project Manager；Team Roster 常用 ME/EE/SW
                if name == "search_content" and clean_args.get("keywords"):
                    _ABBREV_MAP = {
                        "project manager": "PjM",
                        "r&d head":        "R&D Head",
                        "mechanical engineer": "ME",
                        "electrical engineer": "EE",
                        "software engineer":   "SW",
                        "firmware engineer":   "FW",
                    }
                    expanded = []
                    for k in clean_args["keywords"]:
                        abbrev = _ABBREV_MAP.get(k.lower())
                        expanded.append(abbrev if abbrev else k)
                    clean_args["keywords"] = expanded

                # 6. 本輪若已由 resolve_context 鎖定 Sheet，query_excel 必須留在該 Sheet。
                if name == "query_excel":
                    resolution = state.get("context_resolution") or {}
                    forced_sheet = resolution.get("sheet_name")
                    if forced_sheet and not clean_args.get("sheet_name"):
                        clean_args["sheet_name"] = forced_sheet

                tool_output = run_structured_tool(name, clean_args)
                content = tool_output["content"]
        except Exception as e:
            content = f"工具執行失敗：{e}"
            tool_output = {
                "status": "error",
                "content": content,
                "data": {"error": str(e)}
            }

        new_messages.append(ToolMessage(
            content=_compact_tool_content_for_history(content),
            tool_call_id=call_id
        ))

        new_tool_results.append({
            "tool":    name,
            "args":    clean_args,
            "status":  tool_output.get("status", "ok"),
            "summary": content[:200],
            "content": content,
            "data":    tool_output.get("data", {})
        })
        new_log.append({
            "iteration": iteration,
            "action":    name,
            "args":      {k: str(v)[:60] for k, v in clean_args.items()},
            "label":     _ACTION_LABELS.get(name, name)
        })

    # 確定性地更新 session 上下文（不依賴 LLM）
    _update_session_context(state.get("session_id", ""), new_tool_results)

    return {
        "messages":      new_messages,
        "tool_results":  new_tool_results,
        "iteration":     iteration,
        "tool_calls_log": new_log
    }


def reflect_node(state: AgentState) -> Dict:
    """REFLECT：評估目前找到的資料是否足以回答問題"""
    reflection = reflect(
        user_question=state["user_question"],
        tool_results=state["tool_results"]
    )
    return {"last_reflection": reflection.model_dump()}


def answer_node(state: AgentState) -> Dict:
    """生成最終自然語言回答，含來源標注"""
    tool_results = state.get("tool_results", [])
    messages     = state.get("messages", [])

    # 收集所有工具的輸出（list_files / search_filename / Excel 讀取工具都算）
    ANSWER_TOOLS = ("list_files", "search_filename", "search_content", "read_file",
                    "read_excel_full", "query_excel", "excel_pandas_query")
    tool_contents = [
        tr["content"] for tr in tool_results
        if tr["tool"] in ANSWER_TOOLS and tr.get("content")
    ]

    # 整理對話歷史（給 answer 作為背景）
    history = [
        {
            "role": "user" if isinstance(m, HumanMessage) else "assistant",
            "content": m.content
        }
        for m in messages
        if isinstance(m, (HumanMessage, AIMessage)) and m.content
    ]

    has_file_read = any(_is_read_success(tr) for tr in tool_results)
    query_results = [tr for tr in tool_results
                     if tr["tool"] in ("query_excel", "excel_pandas_query") and tr.get("content")]
    answer_mode = None

    if not tool_contents:
        # 沒有任何工具結果 → 從對話歷史回答
        answer = generate_answer_from_history(state["user_question"], history[:-1])
    elif has_file_read or query_results:
        # 有讀到 Excel 內容，或有 query_excel 的精確計算結果 → 用「依資料回答」prompt，
        # 不可走候選清單摘要（否則 query_excel 的答案會被套成「找到N個檔案請選編號」）。
        read_results = [tr for tr in tool_results if _is_read_success(tr)]
        content_parts = ([tr["content"] for tr in read_results]
                         + [tr["content"] for tr in query_results])

        # read_excel_full，或 read_file 沒有命中關鍵字（回傳全文摘要）→ 視為「整份檔案摘要」請求；
        # 純 query_excel 結果（read_results 為空）→ mode=hits，精簡據實回答。
        answer_mode = "full_summary" if any(
            tr["tool"] == "read_excel_full" or "【命中關鍵字】" not in tr["content"]
            for tr in read_results
        ) else "hits"

        answer = generate_answer_from_text(
            question=state["user_question"],
            content_text="\n\n".join(content_parts),
            conversation_history=history[:-1],
            mode=answer_mode
        )
    else:
        # 只有 list_files / search_filename / search_content → 用輕量摘要 prompt
        content_text = "\n\n".join(tool_contents)
        answer = generate_summary_answer(
            question=state["user_question"],
            content_text=content_text
        )

    # 語義檢查：回答語義是「找不到」時，改為追問用戶
    # full_summary 模式會被要求逐面向（整體規模/風險細節/趨勢…）報告，即使已成功
    # 讀到完整檔案內容，仍可能誠實寫出某面向「沒有明確的風險資料」之類陳述——
    # 這只代表該面向沒有資料，不代表整份回答無效。檔案都已完整讀取，追問也問不出
    # 更多，因此 full_summary 不做此檢查，避免正確答案被制式追問訊息蓋掉。
    if answer_mode != "full_summary" and _answer_is_uncertain(answer):
        reflection = state.get("last_reflection") or {}
        followup   = _build_followup(state["user_question"], tool_results, reflection)
        _save_qa_to_context(state.get("session_id", ""), state["user_question"], followup)
        return {
            "response_type": "follow_up",
            "final_content": followup,
            "messages": [AIMessage(content=followup)],
        }

    sources = _extract_sources(tool_results)
    _save_qa_to_context(state.get("session_id", ""), state["user_question"], answer)
    return {
        "response_type": "answer",
        "final_content": answer,
        "sources": sources,
        "messages": [AIMessage(content=answer)],
    }


def followup_node(state: AgentState) -> Dict:
    """追問用戶，等待更多資訊"""
    reflection = state.get("last_reflection") or {}
    question = (
        reflection.get("question_for_user")
        or _build_followup(
            state["user_question"],
            state.get("tool_results", []),
            reflection
        )
    )
    _save_qa_to_context(state.get("session_id", ""), state["user_question"], question)
    return {
        "response_type": "follow_up",
        "final_content": question,
        "messages": [AIMessage(content=question)],
    }


def auto_read_node(state: AgentState) -> Dict:
    """
    強制讀取：當 LLM 找到候選檔案但跳過 read_file 時自動執行。
    不再問 LLM，直接讀取 search 結果中第一個未讀的候選檔案。
    """
    tool_results = state.get("tool_results", [])

    pending_map_path = _pending_sheet_map_path(tool_results)
    if pending_map_path:
        pending_map = next(
            (
                tr for tr in tool_results
                if tr.get("tool") == "read_excel_full"
                and (tr.get("data") or {}).get("read_mode") == "sheet_map"
                and (tr.get("data") or {}).get("file_path") == pending_map_path
            ),
            None,
        )
        sheets = ((pending_map or {}).get("data") or {}).get("sheets") or []
        if len(sheets) == 1 and sheets[0].get("sheet_name"):
            tool_name = "read_excel_full"
            call_args = {
                "file_path": pending_map_path,
                "sheet_name": sheets[0]["sheet_name"],
            }
            return _run_auto_tool_call(state, tool_results, tool_name, call_args)

    # 已讀過的路徑（避免重讀）
    read_paths = {
        tr["args"].get("file_path", "")
        for tr in tool_results if tr.get("tool") in READ_TOOLS
    }

    # 從 search_content / search_filename 結果提取候選路徑
    candidates = []
    search_keywords: List[str] = []
    for tr in tool_results:
        if tr.get("tool") not in ("search_content", "search_filename"):
            continue
        data = tr.get("data", {}) if isinstance(tr.get("data"), dict) else {}
        for c in data.get("candidates", []) or []:
            path = c.get("file_path") or c.get("path")
            if path and path not in read_paths and path not in candidates:
                candidates.append(path)

        for line in tr.get("content", "").split("\n"):
            if "路徑：" in line:
                path = line.split("路徑：", 1)[1].strip()
                if path and path not in read_paths and path not in candidates:
                    candidates.append(path)

        # 只有 search_content 的 keywords 是「內容搜尋詞」，可沿用給 read_file。
        # search_filename 的 query 是「檔名匹配詞」，語意不同，不可當內容關鍵字用，
        # 否則會搜到一堆跟問題無關的命中列（例如用 query="OPL" 去搜 cell 內容）。
        if tr.get("tool") == "search_content":
            kw = tr.get("args", {}).get("keywords") or []
            if isinstance(kw, list):
                search_keywords.extend(kw)
            elif kw:
                search_keywords.append(str(kw))

    if not candidates:
        return {}

    file_path = candidates[0]

    if search_keywords:
        # 有明確的內容關鍵字 → read_file 命中特定列
        tool_name = "read_file"
        call_args = {"file_path": file_path, "keywords": search_keywords}
    else:
        # 沒有內容關鍵字（只透過 search_filename 找到檔案）→ 直接讀完整檔案結構
        tool_name = "read_excel_full"
        call_args = {"file_path": file_path}

    return _run_auto_tool_call(state, tool_results, tool_name, call_args)


def _run_auto_tool_call(state: AgentState, tool_results: List[Dict],
                        tool_name: str, call_args: Dict) -> Dict:
    try:
        tool_output = run_structured_tool(tool_name, call_args)
        content = tool_output["content"]
    except Exception as e:
        content = f"自動讀取失敗：{e}"
        tool_output = {
            "status": "error",
            "content": content,
            "data": {"error": str(e)}
        }

    iteration = state.get("iteration", 0) + 1
    new_tr    = list(tool_results)
    new_entry = {
        "tool":    tool_name,
        "args":    call_args,
        "status":  tool_output.get("status", "ok"),
        "summary": content[:200],
        "content": content,
        "data":    tool_output.get("data", {})
    }
    new_tr.append(new_entry)

    # 確定性更新 session 上下文
    _update_session_context(state.get("session_id", ""), [new_entry])

    new_log = list(state.get("tool_calls_log", []))
    new_log.append({
        "iteration": iteration,
        "action":    tool_name,
        "args":      {k: str(v)[:60] for k, v in call_args.items()},
        "label":     _ACTION_LABELS.get(tool_name, tool_name)
    })

    # 把這次強制讀取寫進 messages，讓 think_node 之後能接著決策
    # （例如收到 Sheet 結構地圖後，由 LLM 挑 sheet 做 Stage 2 深讀）。
    call_id = f"autoread_{uuid.uuid4().hex[:12]}"
    ai_msg = AIMessage(
        content="",
        tool_calls=[{"name": tool_name, "args": call_args, "id": call_id}],
        additional_kwargs={"auto_read": True},
    )
    tool_msg = ToolMessage(
        content=_compact_tool_content_for_history(content),
        tool_call_id=call_id,
    )
    return {
        "messages":      [ai_msg, tool_msg],
        "tool_results":  new_tr,
        "iteration":     iteration,
        "tool_calls_log": new_log
    }


# ── 路由 ─────────────────────────────────────────────

def route_after_think(state: AgentState) -> str:
    """LLM 有 tool_calls → 執行工具；沒有 → 直接回答（或 LLM 自己追問了）"""
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None):
        return "execute"
    return "answer"


def route_after_reflect(state: AgentState) -> str:
    """根據 Reflector 結果決定：繼續搜尋 / 強制讀取 / 回答 / 追問"""
    if state.get("iteration", 0) >= MAX_ITERATIONS:
        return "answer"

    # Stage 1 已取得 Sheet 結構地圖但還沒深讀 → 先交給 auto_read；
    # 單一 sheet 可確定性深讀，多 sheet 則保留既有 think 挑 sheet 行為。
    if _pending_sheet_map_path(state.get("tool_results", [])):
        return "auto_read"

    r          = state.get("last_reflection") or {}
    status     = r.get("status", "need_more_search")
    confidence = r.get("confidence", 0.0)

    if status == "sufficient" and confidence >= 0.6:
        return "answer"
    if status in ("need_user_input", "cannot_answer"):
        return "followup"

    # need_more_search：有候選但未讀取
    if status == "need_more_search":
        tool_results = state.get("tool_results", [])
        if not any(_is_read_success(tr) for tr in tool_results):
            candidate_count = _count_candidates(tool_results)
            if candidate_count == 1:
                return "auto_read"   # 唯一候選 → 強制讀取
            elif candidate_count > 1:
                return "followup"    # 多個候選 → 追問用戶選哪個

    return "think"


def route_after_auto_read(state: AgentState) -> str:
    """強制讀取後：若拿到的是 Sheet 結構地圖（Stage 1）→ 回 think 挑 sheet 深讀；否則照常回答。"""
    if state.get("iteration", 0) >= MAX_ITERATIONS:
        return "answer"
    if _pending_sheet_map_path(state.get("tool_results", [])):
        return "think"
    return "answer"


# ── Graph 建構 ────────────────────────────────────────

def _build_graph():
    g = StateGraph(AgentState)

    g.add_node("compress",  compress_node)
    g.add_node("clarify",   clarify_node)
    g.add_node("resolve_context", resolve_context_node)
    g.add_node("candidate_resolve", candidate_resolve_node)
    g.add_node("query_route", query_route_node)
    g.add_node("think",     think_node)
    g.add_node("execute",   execute_node)
    g.add_node("reflect",   reflect_node)
    g.add_node("answer",    answer_node)
    g.add_node("followup",  followup_node)
    g.add_node("auto_read", auto_read_node)

    g.set_entry_point("compress")
    g.add_edge("compress", "clarify")

    g.add_conditional_edges("clarify", route_after_clarify, {
        "resolve_context": "resolve_context",
        "end":   END        # 問題不夠清楚 → 追問後直接結束本輪
    })
    g.add_conditional_edges("resolve_context", route_after_context_resolve, {
        "execute": "execute",
        "candidate_resolve": "candidate_resolve",
        "query_route": "query_route",
        "think":   "think"
    })
    g.add_conditional_edges("candidate_resolve", route_after_candidate_resolve, {
        "execute": "execute",
        "think":   "think",
        "end":     END,
    })
    g.add_conditional_edges("query_route", route_after_query_route, {
        "execute": "execute",
        "think":   "think",
    })
    g.add_conditional_edges("think", route_after_think, {
        "execute": "execute",
        "answer":  "answer"
    })
    g.add_edge("execute",   "reflect")
    g.add_conditional_edges("auto_read", route_after_auto_read, {
        "think":  "think",
        "answer": "answer",
    })
    g.add_conditional_edges("reflect", route_after_reflect, {
        "think":     "think",
        "answer":    "answer",
        "followup":  "followup",
        "auto_read": "auto_read"
    })
    g.add_edge("answer",   END)
    g.add_edge("followup", END)

    return g.compile(checkpointer=MemorySaver())


_graph = _build_graph()


# ── 公開 API ──────────────────────────────────────────

def get_graph_definition() -> Dict:
    """回傳 agent graph 的 Mermaid 定義與節點清單，供前端流程圖視覺化使用"""
    g = _graph.get_graph()
    return {
        "mermaid": g.draw_mermaid(),
        "nodes":   [n for n in g.nodes.keys() if not n.startswith("__")]
    }


def run(session_id: str, user_message: str) -> Dict:
    """同步執行，回傳結果 dict（與舊版 agent_loop.run 介面相容）"""
    config        = {"configurable": {"thread_id": session_id}}
    initial_state = _build_initial_state(session_id, user_message)

    result = _graph.invoke(initial_state, config=config)

    return {
        "type":       result.get("response_type", "answer"),
        "content":    result.get("final_content", ""),
        "sources":    result.get("sources", []),
        "tool_calls": result.get("tool_calls_log", [])
    }


async def run_streaming(session_id: str, user_message: str) -> AsyncGenerator[str, None]:
    """串流執行，yield SSE 事件字串（與舊版 agent_loop.run_streaming 介面相容）"""
    def sse(event: str, **kwargs) -> str:
        return "data: " + json.dumps({"event": event, **kwargs}, ensure_ascii=False) + "\n\n"

    config        = {"configurable": {"thread_id": session_id}}
    initial_state = _build_initial_state(session_id, user_message)

    # 追蹤工具呼叫 log（answer_node 不回傳此欄位，需自行累積）
    accumulated_tool_calls: List[Dict] = []
    think_fired = False  # 同一個 think 節點只送一次 thinking 事件

    async for event in _graph.astream_events(initial_state, config=config, version="v2"):
        kind      = event["event"]
        node_name = event.get("metadata", {}).get("langgraph_node", "")
        data      = event.get("data", {})
        output    = data.get("output")

        # 每個節點有兩次 on_chain_end：一次是路由結果(str)，一次是節點輸出(dict)
        # 只處理節點輸出（dict 型態）
        is_node_output = isinstance(output, dict)

        if kind == "on_chain_start" and node_name == "compress":
            yield sse("compressing", message="檢查對話長度，必要時壓縮歷史…")

        elif kind == "on_chain_end" and node_name == "compress" and is_node_output:
            yield sse("compressed", message="檢查完成")

        elif kind == "on_chain_start" and node_name == "clarify":
            yield sse("clarifying", message="評估問題中…")

        elif kind == "on_chain_end" and node_name == "clarify" and is_node_output:
            c = output.get("clarification") or {}
            if c.get("status") == "need_clarification":
                yield sse("done",
                          type="follow_up",
                          content=output.get("final_content", ""),
                          sources=[],
                          tool_calls=[])
            else:
                target  = c.get("search_target", "")
                project = c.get("project", "")
                yield sse("clarified",
                          message="問題評估完成，開始搜索",
                          search_target=target,
                          project=project)

        elif kind == "on_chain_end" and node_name == "resolve_context" and is_node_output:
            r = output.get("context_resolution") or {}
            if r.get("resolved"):
                yield sse("context_resolved",
                          message="已根據上下文解析追問",
                          reason=r.get("reason", ""),
                          action=r.get("tool", ""),
                          args={k: str(v)[:80] for k, v in r.get("args", {}).items()})

        elif kind == "on_chain_start" and node_name == "think" and not think_fired:
            think_fired = True
            input_state = data.get("input", {})
            msgs = input_state.get("messages", []) if isinstance(input_state, dict) else []
            prompt_text = _format_messages_for_log(msgs)
            yield sse("thinking", message="AI 正在思考下一步…", prompt=prompt_text)

        elif kind == "on_chain_end" and node_name == "think" and is_node_output:
            think_fired = False  # 重置，下次 think 再送一次
            msgs = output.get("messages", [])
            if msgs:
                last = msgs[-1]
                if getattr(last, "tool_calls", None):
                    tc = last.tool_calls[0]
                    yield sse("thought",
                              action=tc["name"],
                              label=_ACTION_LABELS.get(tc["name"], tc["name"]),
                              args={k: str(v)[:60] for k, v in tc["args"].items()})

        elif kind == "on_chain_start" and node_name == "execute":
            yield sse("tool_start", message="執行工具中…")

        elif kind == "on_chain_end" and node_name == "execute" and is_node_output:
            log     = output.get("tool_calls_log", [])
            results = output.get("tool_results", [])
            accumulated_tool_calls = log  # 用最新完整 log 取代
            if results:
                last = results[-1]
                yield sse("tool_done",
                          action=last["tool"],
                          label=_ACTION_LABELS.get(last["tool"], last["tool"]),
                          summary=last["summary"],
                          full_content=last.get("content", ""))

        elif kind == "on_chain_start" and node_name == "reflect":
            yield sse("reflecting", message="評估目前資料是否足夠…")

        elif kind == "on_chain_end" and node_name == "reflect" and is_node_output:
            r = output.get("last_reflection") or {}
            yield sse("reflect",
                      status=r.get("status"),
                      confidence=round(r.get("confidence", 0), 2),
                      what_found=r.get("what_we_found", ""),
                      missing=r.get("what_is_missing", ""))

        elif kind == "on_chain_start" and node_name == "auto_read":
            yield sse("tool_start", message="強制讀取候選檔案…")

        elif kind == "on_chain_end" and node_name == "auto_read" and is_node_output:
            results = output.get("tool_results", [])
            log     = output.get("tool_calls_log", [])
            if log:
                accumulated_tool_calls = log
            if results:
                last = results[-1]
                yield sse("tool_done",
                          action=last["tool"],
                          label=_ACTION_LABELS.get(last["tool"], last["tool"]) + "（自動）",
                          summary=last["summary"])

        elif kind == "on_chain_start" and node_name == "answer":
            yield sse("answering", message="生成最終回答中…")

        elif kind == "on_chain_end" and node_name in ("answer", "followup") and is_node_output:
            yield sse("done",
                      type=output.get("response_type", "answer"),
                      content=output.get("final_content", ""),
                      sources=output.get("sources", []),
                      tool_calls=accumulated_tool_calls)


def reset_session(session_id: str):
    """清除 session 的對話記憶與上下文（重置對話）"""
    _initialized_sessions.discard(session_id)
    _session_context.pop(session_id, None)


def get_history(session_id: str) -> List[Dict]:
    """取得 session 的對話歷史，格式與舊版 conversation.history 相容"""
    config = {"configurable": {"thread_id": session_id}}
    try:
        state = _graph.get_state(config)
        messages = state.values.get("messages", [])
        return [
            {
                "role":    "user" if isinstance(m, HumanMessage) else "assistant",
                "content": m.content
            }
            for m in messages
            if isinstance(m, (HumanMessage, AIMessage)) and m.content
        ]
    except Exception:
        return []


# ── 內部輔助 ──────────────────────────────────────────

_initialized_sessions: set = set()


def _build_initial_state(session_id: str, user_message: str) -> Dict:
    """
    建構每次對話的初始 state。
    - 第一輪：加 SystemMessage + HumanMessage
    - 後續輪：注入結構化 session 上下文 + HumanMessage
    - 其他欄位每次重置，確保工具計數、反思結果不跨輪次殘留
    """
    is_new = session_id not in _initialized_sessions
    if is_new:
        _initialized_sessions.add(session_id)
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=user_message)
        ]
    else:
        # 注入結構化上下文：把 session 目前討論的檔案/專案告訴 LLM
        context_prefix = _build_context_injection(session_id)
        enhanced = f"{context_prefix}{user_message}" if context_prefix else user_message
        messages = [HumanMessage(content=enhanced)]

    return {
        "messages":        messages,
        "session_id":      session_id,
        "user_question":   user_message,   # 保留原始問題，不含注入內容
        "tool_results":    [],
        "iteration":       0,
        "last_reflection": None,
        "clarification":   None,
        "context_resolution": None,
        "response_type":   "answer",
        "final_content":   "",
        "sources":         [],
        "tool_calls_log":  []
    }


def _answer_is_uncertain(answer: str) -> bool:
    return any(p in answer for p in _UNCERTAIN_PHRASES)


# read_file 命中模式輸出的「記錄 N（Sheet：X，命中位置：Y，命中關鍵字：Z）」
_SOURCE_RECORD_RE = re.compile(r"記錄\s*\d+（Sheet：([^，]+)，命中位置：([^，]+)，命中關鍵字：[^）]+）")
# 命中欄位那一行：  欄位名稱  (位置) = 值 ← 命中
_SOURCE_HIT_VALUE_RE = re.compile(r"^\s*.+?\(([^)]+)\)\s*=\s*(.+?)\s*←\s*命中\s*$")


def _extract_sources(tool_results: List[Dict]) -> List[Dict]:
    """從 read_file / read_excel_full 的輸出中萃取來源citation。

    - read_file 命中模式：每筆「記錄」解析出 sheet / location / value
    - read_excel_full 或全文摘要：沒有單一命中位置，僅標註檔名
    """
    sources = []
    for tr in tool_results:
        if tr["tool"] not in READ_TOOLS:
            continue

        content = tr.get("content", "")
        file_name = None
        for line in content.split("\n"):
            if line.startswith("【檔案】"):
                file_name = line.replace("【檔案】", "").strip()
                break
        if not file_name:
            continue

        lines = content.split("\n")
        found_record = False
        for i, line in enumerate(lines):
            m = _SOURCE_RECORD_RE.search(line)
            if not m:
                continue
            found_record = True
            sheet, location = m.group(1), m.group(2)
            value = None
            for follow in lines[i + 1:i + 6]:
                hv = _SOURCE_HIT_VALUE_RE.match(follow)
                if hv and hv.group(1) == location:
                    value = hv.group(2)
                    break
            sources.append({
                "file_name": file_name,
                "sheet": sheet,
                "location": location,
                "value": value
            })

        if not found_record:
            sources.append({"file_name": file_name})

    return sources


# ── 智能追問分析 ─────────────────────────────────────────

_PROJECT_PATH_PATTERNS = [
    ("Deneb - Documents",     "Deneb"),
    ("Hibiscus2 - Documents", "Hibiscus2"),
    ("Larnaca - Documents",   "Larnaca"),
]

_DOC_TYPE_PATTERNS = [
    (["team roster", "team_list", "team list"],              "人員名單"),
    (["risk assessment", "risk_management", "risk management", "risk_mgmt"], "風險管理文件"),
    (["dfmea"],                                              "DFMEA"),
    (["budget", "budge"],                                    "預算計劃"),
    (["sample"],                                             "樣品計劃"),
    (["opl"],                                                "OPL"),
    (["pcs"],                                                "PCS 文件"),
    (["master tracker"],                                     "Master Tracker"),
    (["weekly", "meeting"],                                  "週報/會議紀錄"),
    (["lessons_learned", "lessons learned"],                 "Lessons Learned"),
    (["bom"],                                                "BOM"),
]


def _extract_project_from_path(path: str) -> Optional[str]:
    for pattern, name in _PROJECT_PATH_PATTERNS:
        if pattern.lower() in path.lower():
            return name
    return None


def _classify_doc_type(filename: str) -> str:
    name_lower = filename.lower()
    for keywords, label in _DOC_TYPE_PATTERNS:
        if any(k in name_lower for k in keywords):
            return label
    return "其他文件"


def _parse_candidates_structured(candidates: List[str]) -> List[Dict]:
    """把 ['filename\n  路徑：path', ...] 解析成結構化 dict"""
    parsed = []
    for c in candidates:
        parts = c.split("\n")
        name = parts[0].strip()
        path = ""
        for p in parts[1:]:
            if "路徑：" in p:
                path = p.replace("路徑：", "").strip()
                break
        parsed.append({
            "name":     name,
            "path":     path,
            "project":  _extract_project_from_path(path),
            "doc_type": _classify_doc_type(name),
        })
    return parsed


def _extract_candidates(tool_results: List[Dict]) -> List[str]:
    """從 search 結果中提取所有候選檔案名稱（含路徑）"""
    candidates = []
    seen = set()
    for tr in tool_results:
        if tr.get("tool") not in ("search_filename", "search_content"):
            continue
        data = tr.get("data", {}) if isinstance(tr.get("data"), dict) else {}
        for c in data.get("candidates", []) or []:
            path = c.get("file_path") or c.get("path") or ""
            name = c.get("file_name") or c.get("name") or ""
            if path and name and path not in seen:
                seen.add(path)
                candidates.append(f"{name}\n  路徑：{path}")

        path = None
        name = None
        for line in tr.get("content", "").split("\n"):
            line = line.strip()
            if line.startswith("路徑："):
                path = line.replace("路徑：", "").strip()
            elif line.startswith("- ") and ".xls" in line.lower():
                name = line.lstrip("- ").split(" (命中")[0].strip()
            if path and name and path not in seen:
                seen.add(path)
                candidates.append(f"{name}\n  路徑：{path}")
                path = None
                name = None
    return candidates


def _count_candidates(tool_results: List[Dict]) -> int:
    """計算 search 結果中的候選檔案數"""
    paths = set()
    for tr in tool_results:
        if tr.get("tool") not in ("search_filename", "search_content"):
            continue
        data = tr.get("data", {}) if isinstance(tr.get("data"), dict) else {}
        for c in data.get("candidates", []) or []:
            path = c.get("file_path") or c.get("path")
            if path:
                paths.add(path)
        for line in tr.get("content", "").split("\n"):
            if line.strip().startswith("路徑："):
                paths.add(line.strip().replace("路徑：", "").strip())
    return len(paths)


def _build_followup(user_question: str, tool_results: List[Dict],
                    reflection: Dict) -> str:
    """
    智能追問：分析搜索結果的缺口類型，問最有幫助的一個問題。

    缺口類型優先順序：
    1. 跨專案分散  → 問「哪個專案？」
    2. 同專案多文件類型 → 問「哪類文件？」
    3. 候選數少（≤3）  → 列出讓用戶選
    4. 無候選       → 問更多關鍵字
    """
    candidates = _extract_candidates(tool_results)

    # ── 有候選：分析分佈類型 ────────────────────────────
    if candidates:
        parsed = _parse_candidates_structured(candidates)

        projects  = [p["project"]  for p in parsed if p["project"]]
        doc_types = [p["doc_type"] for p in parsed]

        unique_projects  = sorted(set(projects))
        unique_doc_types = sorted(set(doc_types))

        # 情況 1：跨多個專案 → 問哪個專案
        if len(unique_projects) > 1:
            opts = "、".join(unique_projects)
            return (
                f"我在多個專案中都找到相關資料（{opts}），"
                f"請問您查詢的是哪個專案？\n\n"
                f"告訴我專案名稱，我會縮小範圍再幫您搜尋。"
            )

        # 情況 2：同專案、多種「有意義」文件類型、且超過 2 個候選 → 問哪類文件
        # 「其他文件」是分類失敗的雜項，不算一種真正可選的類型；
        # 若扣除「其他文件」後只剩 1 種類型，問「OPL 還是其他文件」並無意義，
        # 應改走情況 3/4，直接列出實際候選檔案讓用戶按編號選。
        single_project = unique_projects[0] if len(unique_projects) == 1 else None
        meaningful_doc_types = [d for d in unique_doc_types if d != "其他文件"]
        if single_project and len(meaningful_doc_types) > 1 and len(parsed) > 2:
            opts = "、".join(meaningful_doc_types)
            return (
                f"我在 {single_project} 中的多種文件裡都有相關資料，"
                f"請問您想查的是哪類文件？\n\n"
                f"可選擇：{opts}\n\n"
                f"也可以直接告訴我更具體的需求，我會找最相關的文件。"
            )

        # 情況 3：候選數少（≤3）→ 直接列出讓用戶選
        if len(parsed) <= 3:
            lines = ["我找到以下相關的檔案，請問您要查看哪一個？\n"]
            for i, p in enumerate(parsed, 1):
                lines.append(f"{i}. {p['name']}")
                lines.append(f"   路徑：{p['path']}")
            lines.append("\n請告訴我編號，我會幫您讀取詳細內容。")
            return "\n".join(lines)

        # 情況 4：同專案、候選較多 → 同樣列出清單讓用戶選編號，
        # 並補充說明也可提供更精確的條件縮小範圍
        project_label = single_project or "相關專案"
        doc_label = unique_doc_types[0] if len(unique_doc_types) == 1 else "多種文件"
        lines = [f"我在 {project_label} 中找到 {len(parsed)} 個相關檔案：\n"]
        for i, p in enumerate(parsed, 1):
            lines.append(f"{i}. {p['name']}")
            lines.append(f"   路徑：{p['path']}")
        lines.append("\n請告訴我編號，我會幫您讀取詳細內容。")
        lines.append(
            f"\n也可以提供更精確的條件縮小範圍，例如："
            f"文件的特定版本或日期、更具體的關鍵字（如人名、ID、狀態值），"
            f"或文件用途（{doc_label}）。"
        )
        return "\n".join(lines)

    # ── 無候選：問用戶補充關鍵字 ────────────────────────
    # 優先使用 reflector 分析出的具體缺口說明
    reflector_q = (reflection.get("question_for_user") or "").strip()
    if reflector_q:
        return reflector_q

    return (
        "目前找不到相關資料，能否補充更多資訊協助搜尋？\n\n"
        "例如：\n"
        "• 這份資料在哪個專案（Deneb / Hibiscus2 / Larnaca）？\n"
        "• 有其他關鍵字可以幫助搜尋嗎？\n"
        "• 是哪種文件類型（Risk Assessment、BOM、Team List…）？"
    )
