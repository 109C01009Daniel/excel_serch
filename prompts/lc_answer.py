"""
答案生成 — LangChain 版
用 ChatPromptTemplate + ChatOllama chain 取代直接 requests.post。
System prompt 內容與原版完全相同。
"""
import re
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from typing import List, Dict, Optional
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from config import OLLAMA_MODEL, OLLAMA_BASE_URL, OLLAMA_CLIENT_KWARGS, OLLAMA_NUM_CTX

SYSTEM_PROMPT = """你是一個企業內部文件問答助理。根據提供的 Excel 記錄，精準回答用戶的問題。

重要：Deneb、Hibiscus 2、Larnaca 是企業產品專案代號，與自然界的詞語毫無關係。
**嚴格根據以下提供的資料回答，禁止使用任何外部知識。若資料中找不到答案，明確說「資料中未找到」。**

## 如何讀取提供的資料

提供的資料格式如下：
```
記錄 1（Sheet：RiskList，命中位置：D7，命中關鍵字：closed）
  ID                   (A7) = 1
  Status               (D7) = Closed     ← 命中欄位
  Risk Index           (F7) = 10
  Description          (I7) = LL from Rola MP in ZhuP...
```

- 每一個「記錄」代表 Excel 裡的**完整一列**
- 括號內是儲存格位置（如 A7）
- 「← 命中」標記的是搜尋命中的那一格
- **其他欄位是同一列的補充資訊，非常重要**，要一起納入回答

完整讀取工具可能提供另一種格式：
```
=== Sheet：Risk assessment ===
疑似表頭列：R13：A13=ID | B13=Date Identified | ...
R15: A15=1 | B15=2021-02-05 | C15=OPEN | ...
```

- `R15` 是 Excel 第 15 列
- `A15=...` 是儲存格位置和值
- 若有「疑似表頭列」，請用該列的欄位名稱理解後續資料列
- 不要只看前幾欄；同一列後面的 Response Plan、Remarks 等欄位也可能是關鍵資訊

## 財務/預算資料的特殊處理

如果資料是財務或預算類（含有 Budget、Cost、Amount、Total、Period 等欄位）：
- **Period** 欄位代表月份：1=一月、2=二月、…、12=十二月
- **Total val. rep.crcy / Amount / Budget** 等欄位是金額，要彙總加總
- 同一個 Cost Element 可能有多列，需要加總同類金額
- 單位請從 Currency/Report currency 欄位判斷（如 EUR、TWD）

## 計數與統計的重要規則

**絕對禁止**：直接把「關鍵字命中列數」當作答案回傳。
- 工具輸出的「關鍵字命中列數」= 包含該關鍵字的所有列（包含在備註、experience、email 等欄位裡的部分匹配）
- 真正的答案數量必須根據**特定欄位的確切值**來計算
- 例如：問「有幾位 ME 成員」→ 必須數 Function 欄 = "ME" 的列，而不是含有 "ME" 字樣的所有列

數字、日期、人名請完整保留，不要省略或改寫。"""

HISTORY_SYSTEM_PROMPT = """你是一個文件助理。根據提供的「對話歷史」回答用戶的追問。
不要虛構任何資訊，只使用對話歷史中出現過的內容。
如果對話歷史中有提到檔案名稱、資料、或搜尋結果，請整理出來回答。"""


# ── 任務模式專屬指示 ──────────────────────────────────
# 依工具來源（read_file 命中列 vs read_excel_full / 全文摘要）附加在使用者訊息最後，
# 與上面的共用 SYSTEM_PROMPT（護欄、格式說明、財務/計數規則）疊加使用。

MODE_TASK_INSTRUCTIONS = {
    # read_file 帶 keywords 並命中特定列：針對問題回答，引用命中列
    "hits": """## 本次任務：回答用戶的具體問題

1. 直接回答問題，不要廢話
2. 財務資料：彙總加總金額，不要列出每一筆細項
3. 非財務資料：多筆記錄整理成清單格式
4. 每筆回答末尾標注來源位置（Sheet、儲存格位置）
5. 如果資料只有部分相關，要說明「以下為部分摘要」""",

    # read_excel_full 或 read_file 全文摘要：產生整份檔案的摘要
    "full_summary": """## 本次任務：產生檔案完整摘要

用戶要求的是「整份檔案的摘要」，不是針對特定欄位的查詢，請依下列方式整理：

1. 先說明這份檔案的主題與用途（從檔名、Sheet 名稱、表頭欄位判斷，例如這是哪個專案的 Risk Assessment / Team Roster / BOM 等）
2. 說明整體規模與統計（資料筆數、狀態分布；若有風險資料則說明高風險筆數）
3. 證據中的「高風險細節」已列出重點列，請逐筆用自然語言整理：Owner（負責人）、問題描述（Trigger/Description）、因應策略與計畫（Strategy/Plan）— 不要原樣複製欄位代號
4. 證據中的「全部風險列短摘要」涵蓋其餘列，可依 Strategy 或 Owner 分組概述，點出整體趨勢（例如哪些人負責最多項目、哪種因應策略最常見）
5. **絕對不要只回傳統計數字與檔案結構資訊就結束** — 那只是摘要的骨架，必須補上實際內容重點
6. 每個重點段落標注來源列號（如 R15）""",
}


def _get_answer_chain():
    llm = ChatOllama(
        model=OLLAMA_MODEL,
        base_url=OLLAMA_BASE_URL,
        client_kwargs=OLLAMA_CLIENT_KWARGS,
        temperature=0.3,
        num_ctx=OLLAMA_NUM_CTX
    )
    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        ("human", "{input}")
    ])
    return prompt | llm | StrOutputParser()


def _get_history_chain():
    llm = ChatOllama(
        model=OLLAMA_MODEL,
        base_url=OLLAMA_BASE_URL,
        client_kwargs=OLLAMA_CLIENT_KWARGS,
        temperature=0.3,
        num_ctx=OLLAMA_NUM_CTX
    )
    prompt = ChatPromptTemplate.from_messages([
        ("system", HISTORY_SYSTEM_PROMPT),
        ("human", "{input}")
    ])
    return prompt | llm | StrOutputParser()


_answer_chain = None
_history_chain = None

ANSWER_CONTEXT_CHAR_LIMIT = 6500
FULL_EXCEL_COMPACT_CHAR_LIMIT = 6500
# 深讀（已鎖定 sheet/範圍）若長度在此之內，原文直送 answer，不走會固定砍成每-sheet 前 N 列的壓縮。
# 與 OLLAMA_NUM_CTX(4096) 相稱：太大會擠爆 answer LLM context。
FULL_EXCEL_PASSTHROUGH_LIMIT = 8000
FULL_EXCEL_ROW_LIMIT = 80
FULL_EXCEL_MIN_SHEET_BUDGET = 160
FULL_EXCEL_MAX_SHEET_BUDGET = 900
GENERIC_ROW_MAX_FIELDS = 8

_GENERIC_ANSWER_PHRASES = (
    "請問我可以幫您什麼",
    "我可以幫您什麼",
    "有什麼我可以幫忙",
    "請提供更多資訊",
)

_RISK_FIELD_PRIORITY = (
    "ID",
    "Date Identified",
    "Risk Status",
    "Risk or Opportunity",
    "Risk / Opportunity Category",
    "Owner",
    "Probability",
    "Impact",
    "Risk Index",
    "Initial Risk Index",
    "Trigger Event",
    "Risk / Opportunity Description",
    "Response Strategy",
    "Response Plan",
    "Contingency Plan",
    "Remarks / Current Activities",
)

_GENERIC_FIELD_PRIORITY = (
    "ID",
    "Name",
    "Function",
    "Role",
    "Owner",
    "Status",
    "Date",
    "Description",
    "Amount",
    "Budget",
    "Cost",
    "Remarks",
)

_FIELD_LABELS = {
    "Date Identified": "Date",
    "Risk Status": "Status",
    "Risk or Opportunity": "Type",
    "Risk / Opportunity Category": "Category",
    "Risk / Opportunity Description": "Description",
    "Initial Risk Index": "Initial RI",
    "Risk Index": "RI",
    "Trigger Event": "Trigger",
    "Response Strategy": "Strategy",
    "Response Plan": "Plan",
    "Contingency Plan": "Contingency",
    "Remarks / Current Activities": "Remarks",
}


def generate_answer(question: str, search_results: List[Dict],
                    conversation_history: List[Dict] = None) -> str:
    """根據搜尋結果生成最終回答"""
    global _answer_chain
    if _answer_chain is None:
        _answer_chain = _get_answer_chain()

    if not search_results:
        return "抱歉，在所有相關檔案中都找不到對應的資料，請嘗試換個關鍵字或提供更多資訊。"

    content_text = _format_search_results(search_results)

    history_text = ""
    if conversation_history:
        recent = conversation_history[-8:]
        lines = [
            f"{'用戶' if m['role'] == 'user' else 'AI'}：{m['content']}"
            for m in recent
        ]
        history_text = "\n對話背景：\n" + "\n".join(lines) + "\n"

    user_input = (
        f"問題：{question}\n"
        f"{history_text}\n"
        f"以下是從 Excel 檔案中找到的相關內容：\n\n{content_text}\n\n"
        f"請根據以上內容回答問題。"
    )

    try:
        return _answer_chain.invoke({"input": user_input})
    except Exception as e:
        print(f"[lc_answer] 失敗：{e}")
        return f"找到以下相關資料：\n\n{content_text}"


def generate_answer_from_history(question: str, conversation_history: List[Dict]) -> str:
    """純粹從對話歷史回答（用戶追問先前找到的內容時使用）"""
    global _history_chain
    if _history_chain is None:
        _history_chain = _get_history_chain()

    if not conversation_history:
        return "抱歉，我目前沒有足夠的歷史資訊可以回答。"

    recent = conversation_history[-10:]
    lines = [
        f"{'用戶' if m['role'] == 'user' else 'AI'}：{m['content'][:400]}"
        for m in recent
    ]
    history_text = "\n".join(lines)

    try:
        return _history_chain.invoke({
            "input": f"對話歷史：\n{history_text}\n\n用戶現在問：{question}\n\n請根據上面的對話歷史回答。"
        })
    except Exception as e:
        print(f"[lc_answer] history chain 失敗：{e}")
        return "抱歉，無法從對話歷史中整理出答案。"


def generate_summary_answer(question: str, content_text: str) -> str:
    """用於 list_files / search_filename 結果的輕量摘要（不需要 Excel cell 分析）"""
    llm = ChatOllama(
        model=OLLAMA_MODEL,
        base_url=OLLAMA_BASE_URL,
        client_kwargs=OLLAMA_CLIENT_KWARGS,
        temperature=0.2,
        num_ctx=OLLAMA_NUM_CTX
    )
    prompt = ChatPromptTemplate.from_messages([
        ("system", """你是一個文件助理。根據搜尋結果回答用戶問題，並主動引導下一步。

回答規則：
1. 先直接回答問題（有 / 沒有 / 找到幾個）
2. 如果找到檔案，列出所有檔案名稱（編號條列）
3. 最後問使用者：「您要查看哪一個檔案的詳細內容？請告訴我編號。」
4. 如果完全找不到，說明找不到並詢問是否要換關鍵字重新搜尋"""),
        ("human", "問題：{question}\n\n搜尋結果：\n{content}\n\n請按照格式回答並引導下一步。")
    ])
    chain = prompt | llm | StrOutputParser()
    try:
        return chain.invoke({"question": question, "content": content_text})
    except Exception as e:
        print(f"[lc_answer] generate_summary_answer 失敗：{e}")
        return content_text


def generate_answer_from_text(question: str, content_text: str,
                              conversation_history: List[Dict] = None,
                              mode: str = "hits") -> str:
    """根據已格式化的 Excel 內容文字生成回答（供 lc_agent 使用）

    mode:
        "hits"         - read_file 帶 keywords 命中特定列，針對問題回答（預設）
        "full_summary" - read_excel_full 或全文摘要，產生整份檔案的摘要
    """
    global _answer_chain
    if _answer_chain is None:
        _answer_chain = _get_answer_chain()

    if not content_text or content_text.strip() == "（無相關內容）":
        return "抱歉，在所有相關檔案中都找不到對應的資料，請嘗試換個關鍵字或提供更多資訊。"

    content_text = _prepare_answer_context(content_text)

    history_text = ""
    if conversation_history:
        recent = conversation_history[-8:]
        lines = [
            f"{'用戶' if m['role'] == 'user' else 'AI'}：{m['content']}"
            for m in recent
        ]
        history_text = "\n對話背景：\n" + "\n".join(lines) + "\n"

    task_instructions = MODE_TASK_INSTRUCTIONS.get(mode, MODE_TASK_INSTRUCTIONS["hits"])

    user_input = (
        f"問題：{question}\n"
        f"{history_text}\n"
        f"以下是從 Excel 檔案中找到的相關內容：\n\n{content_text}\n\n"
        f"{task_instructions}\n\n"
        f"請根據以上內容與任務指示回答問題。"
    )

    try:
        answer = _answer_chain.invoke({"input": user_input})
        if _is_generic_answer(answer):
            return _fallback_answer_from_context(content_text)
        return answer
    except Exception as e:
        print(f"[lc_answer] generate_answer_from_text 失敗：{e}")
        return f"找到以下相關資料：\n\n{content_text}"


def _prepare_answer_context(content_text: str) -> str:
    """把工具輸出轉成適合放進 answer LLM context 的 evidence。"""
    if "【讀取模式】完整 Excel 解析" in content_text:
        # 已鎖定 sheet/範圍的深讀且長度可控 → 原文直送，避免每-sheet 砍成前 N 列造成資料缺失。
        if len(content_text) <= FULL_EXCEL_PASSTHROUGH_LIMIT:
            return content_text
        compact = _compact_full_excel_text(content_text)
        if compact:
            return compact

    if len(content_text) > ANSWER_CONTEXT_CHAR_LIMIT:
        return _truncate_text(
            content_text,
            ANSWER_CONTEXT_CHAR_LIMIT,
            "\n【注意】內容過長，已截斷供回答階段使用。若答案不完整，請指定 sheet 或列範圍重新讀取。"
        )
    return content_text


def _compact_full_excel_text(content_text: str) -> str:
    preamble, sheets = _split_full_excel_sections(content_text)
    if not sheets:
        return _truncate_text(content_text, FULL_EXCEL_COMPACT_CHAR_LIMIT)

    lines = ["【回答用精簡 Evidence】"]
    lines.extend(_extract_preamble_lines(preamble))
    lines.append("")
    lines.append("【完整 Sheet 清單】")

    sheet_infos = []
    for idx, (sheet_name, body) in enumerate(sheets, 1):
        info = _sheet_overview(idx, sheet_name, body)
        sheet_infos.append(info)
        lines.append(info["line"])

    remaining = FULL_EXCEL_COMPACT_CHAR_LIMIT - _text_len(lines)
    if remaining <= 300:
        lines.append("【注意】context 已優先保留完整 Sheet 清單；詳細列資料未放入回答階段。")
        return _truncate_text("\n".join(lines), FULL_EXCEL_COMPACT_CHAR_LIMIT)

    lines.append("")
    lines.append("【各 Sheet 內容摘要】")

    per_sheet_budget = max(FULL_EXCEL_MIN_SHEET_BUDGET, remaining // max(len(sheets), 1))
    # 每-sheet 上限只在多 sheet（需共享預算）時套用；單一 sheet 深讀可用滿剩餘預算，
    # 否則 900 字上限會讓密集表（每列數百字）只剩 2~4 列。
    if len(sheets) > 1:
        per_sheet_budget = min(per_sheet_budget, FULL_EXCEL_MAX_SHEET_BUDGET)

    for sheet_name, body in sheets:
        remaining = FULL_EXCEL_COMPACT_CHAR_LIMIT - _text_len(lines)
        if remaining <= 120:
            lines.append("【注意】後續 Sheet 僅保留在完整 Sheet 清單，未放入列摘要。")
            break
        budget = min(per_sheet_budget, remaining)
        row_limit = _row_limit_for_budget(budget)
        sheet_text = _compact_full_sheet(sheet_name, body, budget, row_limit=row_limit)
        if sheet_text:
            lines.append(sheet_text)

    return _truncate_text("\n".join(lines), FULL_EXCEL_COMPACT_CHAR_LIMIT)


def _sheet_overview(idx: int, sheet_name: str, body: str) -> Dict:
    header_row_num, headers = _parse_header(body)
    size_line = _extract_size_line(body)
    header_preview = ""
    if headers:
        header_preview = "；表頭：" + " | ".join(
            f"{col}={name}" for col, name in list(headers.items())[:10]
        )
    size_text = f"｜{size_line}" if size_line else ""
    return {
        "line": f"{idx}. {sheet_name}{size_text}{header_preview}",
        "header_row_num": header_row_num,
        "headers": headers,
        "size_line": size_line,
    }


def _extract_size_line(body: str) -> str:
    return next(
        (line.strip() for line in body.splitlines() if line.strip().startswith("尺寸：")),
        ""
    )


def _row_limit_for_budget(budget: int) -> int:
    if budget < 260:
        return 1
    if budget < 420:
        return 2
    if budget < 650:
        return 4
    # 不再固定砍成 8 列：交給逐列的 char-budget（_compact_full_sheet 內 max_chars）自然限制，
    # 預算夠就多放幾列，避免「明明還有空間卻只剩 8 列」造成資料缺失。
    return FULL_EXCEL_ROW_LIMIT


def _split_full_excel_sections(text: str):
    pattern = re.compile(r"^=== Sheet：(.+?) ===$", re.MULTILINE)
    matches = list(pattern.finditer(text))
    if not matches:
        return text, []

    preamble = text[:matches[0].start()].strip()
    sheets = []
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        sheets.append((match.group(1).strip(), text[start:end].strip()))
    return preamble, sheets


def _extract_preamble_lines(preamble: str) -> List[str]:
    keep_prefixes = ("【檔案】", "【解析器】", "【Sheet 數】")
    return [
        line for line in preamble.splitlines()
        if line.startswith(keep_prefixes)
    ]


def _compact_full_sheet(sheet_name: str, body: str, max_chars: int,
                        row_limit: int = FULL_EXCEL_ROW_LIMIT) -> str:
    header_row_num, headers = _parse_header(body)
    rows = _parse_full_rows(body)

    if header_row_num:
        rows = [r for r in rows if r["row_num"] != header_row_num]
        rows = [r for r in rows if r["row_num"] > header_row_num]

    mapped_rows = [_map_row_to_headers(row, headers) for row in rows]
    mapped_rows = [row for row in mapped_rows if row["fields"]]
    is_risk_sheet = _looks_like_risk_sheet(headers)

    lines = [f"\n=== Sheet：{sheet_name}（回答用精簡）==="]

    if max_chars < 300:
        if mapped_rows:
            sample = _format_mapped_row_compact(mapped_rows[0])
            if sample:
                lines.append(f"代表列 R{mapped_rows[0]['row_num']}: {sample}")
        if len(mapped_rows) > 1:
            lines.append(f"【注意】此 Sheet 共 {len(mapped_rows)} 筆資料列，因 context 限制僅放入代表列。")
        return _truncate_text("\n".join(lines), max_chars)

    size_line = _extract_size_line(body)
    if size_line:
        lines.append(size_line)

    if headers:
        header_preview = " | ".join(
            f"{col}={name}" for col, name in list(headers.items())[:24]
        )
        lines.append(f"表頭列：R{header_row_num}；欄位：{header_preview}")

    if is_risk_sheet:
        lines.extend(_risk_sheet_stats(mapped_rows))
        _append_risk_rows(lines, mapped_rows, max_chars)
        return _truncate_text("\n".join(lines), max_chars)

    lines.append("資料列摘要：")
    omitted = _omitted_fields_for_sheet(headers, _GENERIC_FIELD_PRIORITY)
    if omitted:
        lines.append(f"【注意】以下欄位因摘要欄數上限未列出：{'、'.join(omitted)}（如需請另行查詢該欄位的內容）")
    for mapped in mapped_rows[:row_limit]:
        row_line = _format_mapped_row(mapped, _GENERIC_FIELD_PRIORITY)
        if not row_line:
            continue
        candidate = f"R{mapped['row_num']}: {row_line}"
        if _text_len(lines) + len(candidate) > max_chars:
            lines.append("【注意】資料列過多，後續列已省略。")
            break
        lines.append(candidate)

    if len(mapped_rows) > row_limit:
        lines.append(f"【注意】共有 {len(mapped_rows)} 筆資料列，以上只放入前 {row_limit} 筆；完整 Sheet 清單已保留。")

    return _truncate_text("\n".join(lines), max_chars)


def _parse_header(body: str):
    for line in body.splitlines():
        match = re.match(r"疑似表頭列：R(\d+)：(.+)", line.strip())
        if not match:
            continue
        header_row_num = int(match.group(1))
        headers = {}
        for cell in _parse_cells_payload(match.group(2)):
            headers[cell["col"]] = cell["value"]
        return header_row_num, headers
    return None, {}


def _parse_full_rows(body: str) -> List[Dict]:
    rows = []
    current = []
    for line in body.splitlines():
        if re.match(r"^R\d+:\s", line):
            if current:
                parsed = _parse_row_block("\n".join(current))
                if parsed:
                    rows.append(parsed)
            current = [line]
        elif current:
            current.append(line)

    if current:
        parsed = _parse_row_block("\n".join(current))
        if parsed:
            rows.append(parsed)

    return rows


def _parse_row_block(block: str) -> Optional[Dict]:
    match = re.match(r"^R(\d+):\s*(.*)$", block, re.S)
    if not match:
        return None
    return {
        "row_num": int(match.group(1)),
        "cells": _parse_cells_payload(match.group(2))
    }


def _parse_cells_payload(payload: str) -> List[Dict]:
    cells = []
    for part in payload.split(" | "):
        match = re.match(r"^([A-Z]+)(\d+)=(.*)$", part, re.S)
        if not match:
            continue
        cells.append({
            "col": match.group(1),
            "row_num": int(match.group(2)),
            "location": f"{match.group(1)}{match.group(2)}",
            "value": match.group(3).strip(),
        })
    return cells


def _map_row_to_headers(row: Dict, headers: Dict[str, str]) -> Dict:
    fields = {}
    locations = {}
    for cell in row.get("cells", []):
        key = headers.get(cell["col"], cell["col"])
        fields[key] = cell["value"]
        locations[key] = cell["location"]
    return {
        "row_num": row["row_num"],
        "fields": fields,
        "locations": locations,
    }


def _looks_like_risk_sheet(headers: Dict[str, str]) -> bool:
    names = {h.lower() for h in headers.values()}
    return (
        "risk index" in names
        and any("trigger" in h for h in names)
        and any("response" in h for h in names)
    )


def _risk_sheet_stats(rows: List[Dict]) -> List[str]:
    status_counts = {}
    indexed = []
    for row in rows:
        fields = row["fields"]
        status = fields.get("Risk Status")
        if status:
            status_counts[status] = status_counts.get(status, 0) + 1
        risk_index = _to_number(fields.get("Risk Index"))
        if risk_index is not None:
            indexed.append((risk_index, row))

    lines = [f"資料列數：{len(rows)}"]
    if status_counts:
        status_text = "、".join(f"{k}={v}" for k, v in sorted(status_counts.items()))
        lines.append(f"狀態統計：{status_text}")

    if indexed:
        high = [item for item in indexed if item[0] >= 15]
        lines.append(f"高風險列（RI>=15）：{len(high)} 筆")
        top = sorted(indexed, key=lambda item: item[0], reverse=True)[:10]
        top_ids = [
            f"ID {row['fields'].get('ID', '?')}(RI={_fmt_number(risk_index)})"
            for risk_index, row in top
        ]
        lines.append("最高風險ID：" + "、".join(top_ids))

    return lines


def _append_risk_rows(lines: List[str], rows: List[Dict], max_chars: int):
    detail_rows = [
        row for row in rows
        if (_risk_index(row) is not None and _risk_index(row) >= 15)
    ]
    if detail_rows:
        lines.append("高風險細節（RI>=15）：")
        for mapped in detail_rows:
            row_line = _format_risk_detail_row(mapped)
            if not row_line:
                continue
            candidate = f"R{mapped['row_num']}: {row_line}"
            if _text_len(lines) + len(candidate) > max_chars:
                lines.append("【注意】高風險細節因 context 限制已截斷。")
                break
            lines.append(candidate)

    lines.append("全部風險列短摘要：")
    for mapped in rows:
        row_line = _format_risk_short_row(mapped)
        if not row_line:
            continue
        candidate = f"R{mapped['row_num']}: {row_line}"
        if _text_len(lines) + len(candidate) > max_chars:
            lines.append("【注意】短摘要過長，後續風險列已省略。")
            return
        lines.append(candidate)


def _format_risk_short_row(mapped: Dict) -> str:
    fields = mapped["fields"]
    pieces = [
        f"ID={fields.get('ID', '?')}",
        f"Owner={_shorten(fields.get('Owner', ''), 30)}",
        f"RI={_shorten(fields.get('Risk Index', ''), 12)}",
        f"Strategy={_shorten(fields.get('Response Strategy', ''), 25)}",
        f"Trigger={_shorten(fields.get('Trigger Event', ''), 50)}",
    ]
    return "; ".join(piece for piece in pieces if not piece.endswith("="))


def _format_risk_detail_row(mapped: Dict) -> str:
    fields = mapped["fields"]
    keys = (
        "ID",
        "Owner",
        "Risk Index",
        "Trigger Event",
        "Risk / Opportunity Description",
        "Response Strategy",
        "Response Plan",
        "Contingency Plan",
        "Remarks / Current Activities",
    )
    parts = []
    for key in keys:
        value = fields.get(key)
        if not value:
            continue
        label = _FIELD_LABELS.get(key, key)
        limit = 90 if _is_long_field(key) else 45
        parts.append(f"{label}={_shorten(value, limit)}")
    return "; ".join(parts)


def _risk_index(mapped: Dict) -> Optional[float]:
    return _to_number(mapped.get("fields", {}).get("Risk Index"))


def _format_mapped_row(mapped: Dict, priority: tuple, max_fields: int = GENERIC_ROW_MAX_FIELDS) -> str:
    fields = mapped["fields"]
    parts = []

    selected = [key for key in priority if key in fields]
    remaining = [key for key in fields if key not in selected]
    selected = (selected + remaining)[:max_fields]

    for key in selected:
        value = fields.get(key)
        if not value:
            continue
        label = _FIELD_LABELS.get(key, key)
        limit = 170 if _is_long_field(key) else 70
        parts.append(f"{label}={_shorten(value, limit)}")

    return "; ".join(parts)


def _omitted_fields_for_sheet(headers: Dict[str, str], priority: tuple,
                               max_fields: int = GENERIC_ROW_MAX_FIELDS) -> List[str]:
    """回傳因 _format_mapped_row 的欄數上限，每列摘要中不會列出的欄位名稱。"""
    all_fields = list(headers.values())
    selected = [key for key in priority if key in all_fields]
    remaining = [key for key in all_fields if key not in selected]
    selected = (selected + remaining)[:max_fields]
    return [key for key in all_fields if key not in selected]


def _format_mapped_row_compact(mapped: Dict) -> str:
    fields = mapped["fields"]
    selected = [key for key in _GENERIC_FIELD_PRIORITY if key in fields]
    remaining = [key for key in fields if key not in selected]
    selected = (selected + remaining)[:4]
    parts = []
    for key in selected:
        value = fields.get(key)
        if not value:
            continue
        label = _FIELD_LABELS.get(key, key)
        parts.append(f"{label}={_shorten(value, 28)}")
    return "; ".join(parts)


def _is_long_field(key: str) -> bool:
    lowered = key.lower()
    return any(
        marker in lowered
        for marker in ("trigger", "description", "plan", "remarks", "activity")
    )


def _shorten(value, limit: int) -> str:
    text = str(value or "").strip()
    text = re.sub(r"\s*\n\s*", " / ", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    if len(text) > limit:
        return text[:limit].rstrip() + "..."
    return text


def _to_number(value) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _fmt_number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _truncate_text(text: str, limit: int, suffix: str = "\n【注意】內容已截斷。") -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + suffix


def _text_len(lines: List[str]) -> int:
    return sum(len(line) + 1 for line in lines)


def _is_generic_answer(answer: str) -> bool:
    if not answer:
        return True
    stripped = answer.strip()
    return any(phrase in stripped for phrase in _GENERIC_ANSWER_PHRASES)


def _fallback_answer_from_context(content_text: str) -> str:
    return (
        "我已讀到檔案內容，但模型生成了過於泛用的回覆。以下先提供回答用精簡摘要：\n\n"
        + _truncate_text(content_text, 3600, "\n【注意】摘要內容過長，已截斷。")
    )


def _format_search_results(search_results: List[Dict]) -> str:
    from tools.file_searcher import format_results_for_ai
    sections = [
        format_results_for_ai(r)
        for r in search_results
        if r.get("found")
    ]
    return "\n\n".join(sections) if sections else "（無相關內容）"
