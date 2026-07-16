"""
問題品質評估 — Clarifier
在進入搜索工具之前，先評估用戶的問題是否包含足夠的資訊。
使用 with_structured_output() 確保輸出穩定。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from typing import Literal, Optional, List, Dict
from pydantic import BaseModel, Field
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from config import OLLAMA_MODEL, OLLAMA_BASE_URL, OLLAMA_CLIENT_KWARGS, OLLAMA_NUM_CTX

SYSTEM_PROMPT = """你是一個企業內部 Excel 文件問答系統的問題評估員。
你的唯一任務是判斷：用戶的問題是否有「搜索起點」可以讓 Agent 開始動作。

## 核心設計原則

Agent 可以透過兩種方式填補資訊缺口：
1. **自己搜索**：搜到多個候選檔案後，提供給用戶選擇
2. **追問用戶**：連搜索都無法開始時，才問用戶

所以你的判斷標準只有一個問題：**「Agent 現在能不能下一個搜索 query？」**

## 判斷標準

**clear（放行，讓 Agent 去搜索）**：
- 有任何一個可以下 query 的線索就算 clear：
  - 人名或職位（R&D Head、Asta Chang、Project Manager）
  - 文件類型關鍵字（Risk、Team Roster、BOM、OPL、PCS、Budget）
  - 狀態值（Open、Closed）
  - 縮寫（CRS、QG、ME、DQA）
  - 專案名稱（Deneb、Hibiscus2、Larnaca）
  - 完整檔案路徑或 Excel 檔名（例如 /var/www/.../xxx.xls）
  - 「列出全部 / 有哪些 / 有什麼」類的列舉性問題（例如「有哪些專案的資料？」「列出所有檔案」）— 這類問題本身就是搜索目標，直接放行給 list_files
- 不需要知道答案在哪個檔案 — Agent 會去找
- 不需要問題完整 — 搜索結果會補充缺少的資訊
- 有任何疑慮時，優先選 clear

**need_clarification（攔截，追問用戶）**：
- 完全沒有任何可以下 query 的詞（「幫我找資料」「查一下」「有什麼」）
- 問題的意圖完全無法理解

## 延續性問題（重要）

若輸入裡有【對話時空背景】區塊，且其中已經有 `[檔案]` / `[路徑]`，代表使用者正在討論某個特定檔案。
此時若目前問題使用「這份」「這個檔案」「整份檔案」「它」等指代詞、且沒有提到新的專案/檔案/關鍵字，
視為延續討論同一份檔案 → 直接判定 `clear`：
- `search_target`：填「該檔案的整體內容/重點摘要」之類的描述
- `project`：沿用背景區塊中的 `[專案]`（沒有則填 null）

## 輸出欄位填寫規則

**每次都要填的欄位：**
- `status`：clear 或 need_clarification
- `project`：問題中有提到 Deneb / Hibiscus2 / Larnaca 就填，沒提到填 null
- `search_target`：用一句話描述用戶想找的目標，例如「R&D Head 的姓名」「Open Risk 的數量」「Response Strategy 的值」。clear 和 need_clarification 都要填。

**only need_clarification 才填的欄位：**
- `missing_info`：缺少什麼導致無法搜索
- `question_for_user`：向用戶追問的一句話

## 追問原則（只在 need_clarification 時使用）
- 一次只問一個問題，問最關鍵的：「您想找的是什麼？」
- 給出具體選項讓用戶容易回答
- 範例：「您想找的是哪方面的資料？例如：人員名單、風險文件、預算報表，或某個縮寫的說明？」"""


class ClarificationOutput(BaseModel):
    """問題品質評估結果"""
    status: Literal["clear", "need_clarification"] = Field(
        description="問題是否足夠清楚可以開始搜索"
    )
    project: Optional[str] = Field(
        default=None,
        description="識別到的專案名稱（Deneb/Hibiscus2/Larnaca），未提及填 null"
    )
    search_target: Optional[str] = Field(
        default=None,
        description="用戶想找的目標摘要，例如「R&D Head 的姓名」、「Open Risk 數量」"
    )
    missing_info: Optional[str] = Field(
        default=None,
        description="need_clarification 時說明缺少什麼，clear 時填 null"
    )
    question_for_user: Optional[str] = Field(
        default=None,
        description="need_clarification 時向用戶提問的一句話（繁體中文），clear 時填 null"
    )


_chain = None


def _get_chain():
    llm = ChatOllama(
        model=OLLAMA_MODEL,
        base_url=OLLAMA_BASE_URL,
        client_kwargs=OLLAMA_CLIENT_KWARGS,
        temperature=0.1,
        num_ctx=OLLAMA_NUM_CTX
    ).with_structured_output(ClarificationOutput)

    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        ("human", "{input}")
    ])
    return prompt | llm


def clarify(user_question: str,
            conversation_history: List[Dict] = None,
            context_block: str = "") -> ClarificationOutput:
    """
    評估問題是否有足夠資訊進行文件搜索。
    回傳 ClarificationOutput Pydantic 物件。
    失敗時保守地放行（status=clear），不卡住用戶。
    """
    global _chain
    if _chain is None:
        _chain = _get_chain()

    history_text = ""
    if conversation_history:
        recent = conversation_history[-4:]
        lines = [
            f"{'用戶' if m['role'] == 'user' else 'AI'}：{m['content'][:200]}"
            for m in recent
        ]
        history_text = "【對話歷史】\n" + "\n".join(lines) + "\n\n"

    input_text = f"{context_block}{history_text}【當前問題】{user_question}"

    try:
        return _chain.invoke({"input": input_text})
    except Exception as e:
        print(f"[lc_clarifier] 評估失敗，預設放行：{e}")
        return ClarificationOutput(status="clear", search_target=user_question)
