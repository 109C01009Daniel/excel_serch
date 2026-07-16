"""
Reflector — LangChain 版
用 with_structured_output() 取代手動 JSON 解析，輸出穩定的 Pydantic 物件。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from typing import Literal, Optional, List, Dict
from pydantic import BaseModel, Field
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from config import OLLAMA_MODEL, OLLAMA_BASE_URL, OLLAMA_CLIENT_KWARGS, OLLAMA_NUM_CTX

READ_TOOLS = {"read_file", "read_excel_full"}

SYSTEM_PROMPT = """你是一個搜尋品質評估員。評估目前找到的資料是否足以回答用戶的問題。

## 搜尋覆蓋度規則（最優先，必須先判斷）

- 只用了 search_filename 且找不到結果 → 必須回傳 **need_more_search**（還沒試 search_content）
- search_filename 找不到 ≠ 資料不存在，很可能需要改用 search_content 搜 cell 內容

## 評估標準

**sufficient（可以回答）**：
- 找到的資料直接、完整對應用戶的問題，不需要猜測

**need_more_search（需要繼續搜尋）**：
- 找到相關檔案但內容不完整，需要 read_file 或 read_excel_full 讀取
- 搜尋工具組合還不完整（只搜了檔名還沒搜內容）

**need_user_input（需要追問用戶）**：
- 找到 2 個以上的候選檔案，不確定用戶要哪個 → 應列出選項讓用戶選
- 找到的檔案有多個 Sheet，不清楚用戶要看哪個部分
- 問題太模糊，需要用戶提供更具體的關鍵字或範圍
- search_filename 和 search_content 都試過，仍找不到線索

**cannot_answer（無法回答）**：
- 已嘗試所有工具方向，確認資料不存在

## 追問優先原則
寧可多問一次用戶，也不要自己猜測或讀錯檔案。
找到多個候選時，應追問用戶選擇，而非自動讀取第一個。"""


class ReflectionOutput(BaseModel):
    """搜尋結果評估"""
    status: Literal["sufficient", "need_more_search", "need_user_input", "cannot_answer"] = Field(
        description="評估狀態"
    )
    confidence: float = Field(ge=0.0, le=1.0, description="回答信心度 0.0~1.0")
    what_we_found: str = Field(description="簡短描述找到了什麼")
    what_is_missing: Optional[str] = Field(default=None, description="還缺少什麼，沒缺填 null")
    question_for_user: Optional[str] = Field(default=None, description="需要追問用戶時的問題，否則填 null")
    search_suggestion: Optional[str] = Field(default=None, description="繼續搜尋的建議，否則填 null")


def _build_summary(tool_results: List[Dict]) -> str:
    """把工具執行結果壓縮成文字摘要"""
    lines = []
    for i, tr in enumerate(tool_results, 1):
        tool = tr.get("tool", "unknown")
        summary = tr.get("summary", tr.get("content", ""))
        data = tr.get("data", {}) if isinstance(tr.get("data"), dict) else {}
        lines.append(f"工具{i}（{tool}）：{summary}")

        if data:
            if "candidate_count" in data:
                lines.append(f"  → candidate_count={data.get('candidate_count')}")
            if "total_hits" in data:
                lines.append(f"  → total_hits={data.get('total_hits')}, found={data.get('found')}")
            if data.get("file_path"):
                lines.append(f"  → file_path={data.get('file_path')}")

        if tool in READ_TOOLS and isinstance(data, dict):
            hits = data.get("total_hits", 0)
            found = data.get("found", False)
            lines.append(f"  → 找到 {hits} 筆命中，found={found}")
            for j, result in enumerate(data.get("results", [])[:2], 1):
                hit_row = result.get("hit_row", {})
                if hit_row:
                    fields = ", ".join(
                        f"{v['header']}={str(v['value'])[:30]}"
                        for v in list(hit_row.values())[:5]
                    )
                    lines.append(f"  記錄{j}：{fields}")
    return "\n".join(lines)


def _fallback(tool_results: List[Dict]) -> ReflectionOutput:
    """LLM 失敗時的規則判斷"""
    executed = [tr.get("tool", "") for tr in tool_results]
    has_read = bool(set(executed) & READ_TOOLS)
    has_data = any(
        tr.get("data") and isinstance(tr["data"], dict) and (
            tr["data"].get("found") or tr["data"].get("read_mode") in ("full_summary", "full_excel")
        )
        for tr in tool_results if tr.get("tool") in READ_TOOLS
    )
    has_read_content = any(
        tr.get("content") and "無法讀取檔案" not in tr.get("content", "")
        for tr in tool_results if tr.get("tool") in READ_TOOLS
    )

    if has_read and (has_data or has_read_content):
        return ReflectionOutput(
            status="sufficient", confidence=0.6,
            what_we_found="已讀取檔案並找到相關記錄"
        )
    elif has_read:
        return ReflectionOutput(
            status="need_user_input", confidence=0.5,
            what_we_found="已搜尋但找不到資料",
            question_for_user="找不到符合的資料，請問可以提供更多細節嗎？"
        )
    elif executed:
        return ReflectionOutput(
            status="need_more_search", confidence=0.4,
            what_we_found="已找到候選檔案，尚未讀取內容"
        )
    return ReflectionOutput(
        status="need_more_search", confidence=0.3,
        what_we_found="尚未執行任何搜尋"
    )


def _get_chain():
    llm = ChatOllama(
        model=OLLAMA_MODEL,
        base_url=OLLAMA_BASE_URL,
        client_kwargs=OLLAMA_CLIENT_KWARGS,
        temperature=0.1,
        num_ctx=OLLAMA_NUM_CTX
    ).with_structured_output(ReflectionOutput)

    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        ("human", "{input}")
    ])
    return prompt | llm


_chain = None

def _is_file_lookup_question(user_question: str) -> bool:
    q = (user_question or "").lower()
    return any(marker in q for marker in (
        "有沒有", "是否有", "哪個檔案", "哪一個檔案", "哪個文件", "哪一個文件",
        "文件在哪", "檔案在哪", "在哪裡", "在哪",
        "有?", "有？",
    ))


def _check_tool_coverage(tool_results: List[Dict],
                         user_question: str = "") -> Optional[ReflectionOutput]:
    """
    規則前置檢查：確保至少嘗試足夠的工具組合才能放棄。
    回傳非 None 表示強制覆寫 LLM 判斷。
    """
    executed = {tr.get("tool", "") for tr in tool_results}
    search_tools = executed & {"search_filename", "search_content"}

    # 檔名搜尋已找到候選時，對「有沒有某類文件 / 文件在哪裡」這類問題可直接回答檔名與路徑；
    # 不需要讀檔內容，也不應因多個候選而一律追問。
    if search_tools == {"search_filename"} and _is_file_lookup_question(user_question):
        candidate_count = sum(
            tr.get("data", {}).get("candidate_count", 0)
            for tr in tool_results
            if isinstance(tr.get("data"), dict) and tr.get("tool") == "search_filename"
        )
        if candidate_count > 0:
            return ReflectionOutput(
                status="sufficient",
                confidence=0.7,
                what_we_found=f"已透過檔名搜尋找到 {candidate_count} 個候選文件",
            )

    # 完全沒有用過任何工具 → 不允許回答，強制先搜尋
    if not executed:
        return ReflectionOutput(
            status="need_more_search", confidence=0.0,
            what_we_found="尚未執行任何搜尋",
            what_is_missing="必須先使用 search_filename 或 search_content 搜尋，不能直接回答"
        )

    # 只用了 search_filename 且全部無結果 → 必須繼續試 search_content
    if search_tools == {"search_filename"}:
        all_empty = all(
            tr.get("status") == "empty" or
            "找不到" in tr.get("content", "") or
            "找不到" in tr.get("summary", "")
            for tr in tool_results if tr.get("tool") == "search_filename"
        )
        if all_empty:
            return ReflectionOutput(
                status="need_more_search", confidence=0.3,
                what_we_found="檔名搜尋無結果",
                what_is_missing="尚未搜尋 cell 內容（search_content）",
                search_suggestion="改用 search_content 搜尋 cell 內容"
            )

    # search_content 找到候選但還沒讀取 → 必須繼續 read_file
    if "search_content" in executed and not (executed & READ_TOOLS):
        has_candidates = any(
            (
                isinstance(tr.get("data"), dict) and
                tr["data"].get("candidate_count", 0) > 0
            ) or "找到" in tr.get("content", "")
            for tr in tool_results if tr.get("tool") == "search_content"
        )
        if has_candidates:
            return ReflectionOutput(
                status="need_more_search", confidence=0.4,
                what_we_found="已找到候選檔案，尚未讀取內容",
                what_is_missing="需要呼叫 read_file 或 read_excel_full 讀取檔案內容"
            )

    return None


def reflect(user_question: str, tool_results: List[Dict],
            conversation_history: List[Dict] = None) -> ReflectionOutput:
    """
    評估目前找到的資料是否足以回答問題。
    回傳 ReflectionOutput Pydantic 物件（不再是 dict）。
    """
    global _chain
    if _chain is None:
        _chain = _get_chain()

    if not tool_results:
        return ReflectionOutput(
            status="need_more_search", confidence=0.3,
            what_we_found="尚未執行任何搜尋"
        )

    # 規則前置檢查：不讓 LLM 在工具覆蓋不足時就放棄
    coverage_check = _check_tool_coverage(tool_results, user_question)
    if coverage_check is not None:
        return coverage_check

    summary = _build_summary(tool_results)
    user_input = f"用戶問題：{user_question}\n\n目前已執行的工具與結果：\n{summary}\n\n請評估目前找到的資料是否足以完整回答用戶的問題。"

    try:
        return _chain.invoke({"input": user_input})
    except Exception as e:
        print(f"[lc_reflector] 失敗，使用 fallback：{e}")
        return _fallback(tool_results)
