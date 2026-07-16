"""
對話摘要壓縮器
當對話歷史達到閾值（4 輪 or 8000 字）時，將舊訊息壓縮成結構化摘要。
後續 think_node 只看「摘要 + 本輪新訊息」，大幅縮短 context。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from typing import List
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, BaseMessage
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from config import OLLAMA_MODEL, OLLAMA_BASE_URL, OLLAMA_CLIENT_KWARGS, OLLAMA_NUM_CTX

SYSTEM_PROMPT = """你是企業文件問答系統的對話摘要員。
將提供的對話歷史壓縮成結構化摘要，讓後續 AI 快速掌握脈絡。

## 保留的內容
- 討論的專案（Deneb / Hibiscus2 / Larnaca）
- 已確認的文件名稱與路徑
- 已確認的具體事實（人名、數值、日期、狀態）
- 尚未解決的用戶問題

## 捨棄的內容
- 工具呼叫的詳細輸出
- 搜索過程的中間步驟與失敗嘗試
- 重複問答
- 已選定文件前的候選清單

## 輸出格式（繁體中文，精簡）
【專案】Deneb
【文件】Deneb Bullet Team Roster_PMX updated.xlsx
【已確認事實】
- R&D Head = Vincent Yu
- Project Manager = Asta Chang (email: asta.chang@primax.com.tw)
- ME 成員 3 位：Kevin Wang、Sam Tsai、Felix Hung
【未解決】（若無則省略此項）

若有先前摘要，請合併更新，不要重複列出相同事實。"""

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
        )
    return _llm


def _format_for_summary(messages: List[BaseMessage]) -> str:
    """格式化訊息供摘要使用，只保留 Human/AI，略過 Tool（太冗長）"""
    lines = []
    for m in messages:
        if isinstance(m, SystemMessage):
            continue
        elif isinstance(m, HumanMessage) and m.content:
            content = m.content
            # 去除 context_injection 區塊（以【對話時空背景開頭）
            if "【對話時空背景" in content:
                parts = content.split("\n\n")
                content = parts[-1].strip() if parts else content
            if content.strip():
                lines.append(f"用戶：{content[:400]}")
        elif isinstance(m, AIMessage) and m.content:
            lines.append(f"AI：{m.content[:400]}")
    return "\n".join(lines)


def summarize(messages: List[BaseMessage], prev_summary: str = "") -> str:
    """
    將對話歷史壓縮成結構化摘要。
    若有先前摘要（prev_summary），會合併更新而非重新開始。
    失敗時回傳空字串（不壓縮，保持原行為）。
    """
    history_text = _format_for_summary(messages)
    if not history_text.strip() and not prev_summary.strip():
        return ""

    input_parts = []
    if prev_summary.strip():
        input_parts.append(f"【先前摘要（請合併更新）】\n{prev_summary}")
    if history_text.strip():
        input_parts.append(f"【新增對話】\n{history_text}")

    input_text = "\n\n".join(input_parts)

    # input_text 當「變數值」傳入，不可內插進模板字串——否則內容裡的 {...}
    # （如 query_excel 的參數/輸出）會被 ChatPromptTemplate 當成模板變數而報錯。
    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        ("human", "請將以下內容壓縮成摘要：\n\n{input_text}")
    ])

    try:
        chain = prompt | _get_llm()
        result = chain.invoke({"input_text": input_text})
        return result.content.strip()
    except Exception as e:
        print(f"[lc_summarizer] 摘要生成失敗：{e}")
        return ""
