"""
LangChain 工具層
把 Excel 搜尋與讀取函式包裝成 @tool，供 LangGraph agent 使用。
"""
import json
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from typing import List, Optional
from langchain_core.tools import tool

from tools.sql_search import search_candidate_files, get_hit_locations_for_file
from tools.query_excel import query_excel_structured
from tools.filename_search import search_filename as _search_filename
from tools.file_lister import list_files as _list_files
from tools.excel_reader import (
    read_excel, read_targeted_rows, read_excel_full_text,
    build_sheet_map, format_sheet_map_text,
    _index_columns, _meaningful_cell_count,
)
from tools.file_searcher import search_in_excel, format_results_for_ai


_FILENAME_QUERY_EXPANSIONS = [
    (
        ("關鍵零件清單", "關鍵零件", "零件清單", "key part list", "key parts list", "keypartlist"),
        ["Key Part List", "key_part_list", "part list"],
    ),
    (
        ("風險管理", "風險清單", "risk management", "risk assessment"),
        ["Risk Management", "Risk Assessment", "risk"],
    ),
    (
        ("人員名單", "團隊名單", "team list", "team roster"),
        ["Team Roster", "Team List", "team"],
    ),
]


def _expanded_filename_queries(query: str) -> List[str]:
    queries = []
    raw = (query or "").strip()
    if raw:
        queries.append(raw)

    lowered = raw.lower()
    for triggers, expansions in _FILENAME_QUERY_EXPANSIONS:
        if any(trigger in lowered or trigger in raw for trigger in triggers):
            queries.extend(expansions)

    deduped = []
    seen = set()
    for q in queries:
        key = q.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(q)
    return deduped


def _candidate_data(results: List[dict]) -> List[dict]:
    return [
        {
            "file_name": r.get("file_name"),
            "file_path": r.get("file_path"),
            "project": r.get("project"),
            "folder": r.get("folder"),
            "match_count": r.get("match_count"),
            "matched_keywords": r.get("matched_keywords", []),
            "matched_query": r.get("matched_query"),
            "relevance": r.get("relevance"),
        }
        for r in results
    ]


def search_filename_structured(query: str, project: Optional[str] = None) -> dict:
    merged = {}
    for q in _expanded_filename_queries(query):
        for r in _search_filename(q, project, limit=8):
            path = r.get("file_path")
            if not path:
                continue
            existing = merged.get(path)
            enriched = {**r, "matched_query": q}
            if existing is None or enriched.get("relevance", 0) > existing.get("relevance", 0):
                merged[path] = enriched

    results = sorted(merged.values(), key=lambda r: r.get("relevance", 0), reverse=True)[:5]
    data = {
        "query": query,
        "expanded_queries": _expanded_filename_queries(query),
        "project": project,
        "candidate_count": len(results),
        "candidates": _candidate_data(results),
    }

    if not results:
        return {
            "status": "empty",
            "content": f"找不到符合「{query}」的檔案名稱。",
            "data": data,
        }

    lines = [f"找到 {len(results)} 個符合「{query}」的檔案："]
    for r in results:
        lines.append(
            f"- [{r['project']}] {r['file_name']}\n"
            f"  路徑：{r['file_path']}"
        )
    return {"status": "ok", "content": "\n".join(lines), "data": data}


@tool
def search_filename(query: str, project: Optional[str] = None) -> str:
    """搜尋 Excel 檔案名稱。當用戶提到特定文件名稱或文件類型時使用。
    例如：找 Risk Management 文件、找 thermal test 報告。

    Args:
        query: 檔名關鍵字，例如 "Risk Management"
        project: 限定專案範圍，例如 "Larnaca"（可選，不確定時省略）
    """
    return search_filename_structured(query, project)["content"]


def search_content_structured(keywords: List[str], project: Optional[str] = None) -> dict:
    results = search_candidate_files(keywords, project_hint=project, limit=5)
    data = {
        "keywords": keywords,
        "project": project,
        "candidate_count": len(results),
        "candidates": _candidate_data(results),
    }

    if not results:
        return {
            "status": "empty",
            "content": f"在資料庫中找不到含有 {keywords} 的檔案。",
            "data": data,
        }

    lines = [f"找到 {len(results)} 個含有相關內容的檔案："]
    for r in results:
        lines.append(
            f"- {r['file_name']} (命中 {r['match_count']} 筆)\n"
            f"  命中關鍵字：{r['matched_keywords']}\n"
            f"  路徑：{r['file_path']}"
        )
    return {"status": "ok", "content": "\n".join(lines), "data": data}


@tool
def search_content(keywords: List[str], project: Optional[str] = None) -> str:
    """搜尋 Excel 檔案的 cell 內容。當用戶要找特定數值、狀態值、人名、縮寫等資料時使用。
    例如：找 Closed 狀態的風險、找 2023 年 11 月的預算、找含 CRS 的檔案。

    Args:
        keywords: 關鍵字清單，例如 ["CRS"] 或 ["Closed", "Risk"]
        project:  限定專案範圍，例如 "Hibiscus2"（可選，用戶指定特定專案時填入）
    """
    return search_content_structured(keywords, project)["content"]


def read_file_structured(file_path: str, keywords: Optional[List[str]] = None) -> dict:
    if not os.path.exists(file_path):
        content = f"檔案不存在：{file_path}"
        return {
            "status": "error",
            "content": content,
            "data": {
                "file_path": file_path,
                "keywords": keywords or [],
                "error": content,
            },
        }

    kw = keywords or []

    # 針對已選定 file_path 查精確命中位置，避免跨專案候選池干擾。
    hits = get_hit_locations_for_file(file_path, kw, limit=100) if kw else []

    # 有 hits 用定點讀取，否則全讀
    excel_data = read_targeted_rows(file_path, hits) if hits else read_excel(file_path)

    base_data = {
        "file_path": file_path,
        "file_name": os.path.basename(file_path),
        "keywords": kw,
        "sql_hits": hits,
        "sql_hit_count": len(hits),
    }

    if not excel_data:
        content = f"無法讀取檔案：{file_path}"
        return {"status": "error", "content": content, "data": {**base_data, "error": content}}

    if excel_data.get("error") and not excel_data.get("sheets"):
        content = f"無法讀取檔案：{file_path}\n錯誤：{excel_data['error']}"
        return {
            "status": "error",
            "content": content,
            "data": {**base_data, "error": excel_data["error"]},
        }

    file_result = search_in_excel(excel_data, kw)

    if file_result.get("found"):
        content = format_results_for_ai(file_result)
        return {
            "status": "ok",
            "content": content,
            "data": {
                **base_data,
                "read_mode": "targeted" if hits else "full",
                "found": True,
                "total_hits": file_result.get("total_hits", 0),
                "matched_keywords": file_result.get("matched_keywords", []),
                "results": file_result.get("results", []),
                "sheet_count": excel_data.get("total_sheets", 0),
            },
        }

    # 找不到關鍵字（或無關鍵字）→ 回傳整個檔案的全文摘要
    content = _full_summary(excel_data)
    return {
        "status": "ok",
        "content": content,
        "data": {
            **base_data,
            "read_mode": "full_summary",
            "found": False,
            "total_hits": 0,
            "matched_keywords": [],
            "sheet_count": excel_data.get("total_sheets", 0),
        },
    }


@tool
def read_file(file_path: str, keywords: Optional[List[str]] = None) -> str:
    """讀取指定 Excel 檔案內容。
    - 有 keywords：搜尋並回傳命中的資料列
    - 無 keywords 或找不到命中：回傳整個檔案的摘要（所有欄位與前幾列資料）
    必須在 search_filename 或 search_content 找到檔案路徑後才呼叫。

    Args:
        file_path: Excel 檔案的完整路徑
        keywords:  要在檔案中搜尋的關鍵字清單（可選，不填則讀全文）
    """
    return read_file_structured(file_path, keywords)["content"]


def _full_summary(excel_data: dict) -> str:
    """把整個 Excel 檔案的內容轉成可讀文字。偵測到表頭的 sheet → 用欄名標註並排除
    空白模板列；偵測不到 → 退回原始「座標=值」輸出（保留 metadata/自由格式 sheet）。"""
    max_chars = 20000
    lines = [
        f"【檔案】{excel_data['file_name']}",
        f"【Sheet 數】{excel_data['total_sheets']}",
        ""
    ]
    for sheet in excel_data.get("sheets", []):
        lines.append(f"=== Sheet：{sheet['sheet_name']} ({sheet['total_rows']} 列) ===")

        # 用偵測到的表頭把座標換成欄名（read_excel/read_targeted_rows 已附 header_cells）
        colmap = {c.get("col"): str(c.get("value", "")).strip()
                  for c in sheet.get("header_cells", [])}
        header_row_num = sheet.get("header_row_num")
        if colmap and header_row_num:
            preview = " | ".join(c.get("value", "") for c in sheet.get("header_cells", [])[:20])
            lines.append(f"表頭（R{header_row_num}）：{preview}")

        data_min_cells = max(2, round(len(colmap) * 0.25)) if colmap else 0
        id_cols = _index_columns(colmap)

        skipped_template = 0
        for row in sheet.get("rows", []):
            cells = [c for c in row.get("cells", []) if str(c.get("value", "")).strip()]
            # 表頭下方、有意義格數(排索引欄+空殼骨架)填不到 25% 的列 = 垃圾列，跳過
            if (colmap and header_row_num and row.get("row_num", 0) > header_row_num
                    and _meaningful_cell_count(cells, id_cols) < data_min_cells):
                skipped_template += 1
                continue
            label_ok = (colmap and header_row_num
                        and row.get("row_num", 0) >= header_row_num)
            vals = []
            for cell in cells:
                v = str(cell.get("value", "")).strip()
                loc = cell.get("location", "")
                if label_ok:
                    vals.append(f"{colmap.get(cell.get('col'), loc)}={v}")
                else:
                    vals.append(f"{loc}={v}" if loc else v)
            if vals:
                line = f"  R{row.get('row_num')}: " + " | ".join(vals)
                if sum(len(x) + 1 for x in lines) + len(line) > max_chars:
                    lines.append("  【注意】內容過長，read_file 摘要已截斷；若要完整解析請使用 read_excel_full。")
                    return "\n".join(lines)
                lines.append(line)
        if skipped_template:
            lines.append(f"  （已略過 {skipped_template} 個空白模板列）")
        lines.append("")
    return "\n".join(lines)


@tool
def read_excel_full(file_path: str, sheet_name: Optional[str] = None,
                    start_row: Optional[int] = None, end_row: Optional[int] = None) -> str:
    """完整解析指定 Excel 檔案內容。當用戶要求「讀整份文件」、「內容摘要」、「完整看一下」、
    或指定的檔案是舊版 .xls 時使用。會保留 Sheet、列號、欄位位置、日期、合併儲存格與疑似表頭。

    Args:
        file_path: Excel 檔案的完整路徑
        sheet_name: 指定 Sheet 名稱（可選，不填則讀所有 Sheet）
        start_row: 起始列號，1-based（可選）
        end_row: 結束列號，1-based（可選）
    """
    return read_excel_full_structured(
        file_path=file_path,
        sheet_name=sheet_name,
        start_row=start_row,
        end_row=end_row,
    )["content"]


# 兩階段讀取門檻：超過就先回傳 Sheet 結構地圖（Stage 1），避免整檔直讀在回答階段被壓縮吃掉資料。
LARGE_FILE_ROW_THRESHOLD = 30      # 單檔資料列總數
MULTI_SHEET_ROW_THRESHOLD = 12     # 多 sheet 時的列數下限


def _is_large_for_full_read(sheet_map: dict) -> bool:
    data_sheets = [s for s in sheet_map.get("sheets", []) if s.get("total_rows", 0) > 0]
    total_rows = sheet_map.get("total_rows", 0)
    if total_rows > LARGE_FILE_ROW_THRESHOLD:
        return True
    # 多 sheet 且有一定列數 → 整檔直讀會被每-sheet 上限砍列，改走兩階段
    return len(data_sheets) > 1 and total_rows > MULTI_SHEET_ROW_THRESHOLD


def read_excel_full_structured(file_path: str, sheet_name: Optional[str] = None,
                               start_row: Optional[int] = None,
                               end_row: Optional[int] = None) -> dict:
    if not os.path.exists(file_path):
        content = f"檔案不存在：{file_path}"
        return {
            "status": "error",
            "content": content,
            "data": {
                "file_path": file_path,
                "file_name": os.path.basename(file_path),
                "sheet_name": sheet_name,
                "start_row": start_row,
                "end_row": end_row,
                "error": content,
            },
        }

    # Stage 1：未鎖定任何 sheet/範圍，且檔案偏大 → 先回傳結構地圖，讓 agent 依問題挑 sheet 再深讀。
    if sheet_name is None and start_row is None and end_row is None:
        sheet_map = build_sheet_map(file_path)
        if sheet_map and _is_large_for_full_read(sheet_map):
            content = format_sheet_map_text(sheet_map)
            return {
                "status": "ok",
                "content": content,
                "data": {
                    "file_path": file_path,
                    "file_name": os.path.basename(file_path),
                    "sheet_name": None,
                    "start_row": None,
                    "end_row": None,
                    "read_mode": "sheet_map",
                    "sheet_count": sheet_map["sheet_count"],
                    "sheets": sheet_map["sheets"],
                    "truncated": False,
                    "error": None,
                },
            }

    content = read_excel_full_text(
        file_path=file_path,
        sheet_name=sheet_name,
        start_row=start_row,
        end_row=end_row,
    )
    is_error = content.startswith(("讀取失敗：", "找不到 Sheet：", "讀取範圍錯誤："))
    return {
        "status": "error" if is_error else "ok",
        "content": content,
        "data": {
            "file_path": file_path,
            "file_name": os.path.basename(file_path),
            "sheet_name": sheet_name,
            "start_row": start_row,
            "end_row": end_row,
            "read_mode": "full_excel",
            "truncated": "【注意】內容超過" in content,
            "error": content if is_error else None,
        },
    }


def list_files_structured(project: Optional[str] = None,
                          folder_hint: Optional[str] = None) -> dict:
    result = _list_files(project, folder_hint, limit=15)
    data = {
        "project": project,
        "folder_hint": folder_hint,
        "total": result["total"],
        "projects": result["projects"],
        "files": result["files"],
        "candidate_count": len(result["files"]),
        "candidates": _candidate_data(result["files"]),
    }

    if result["total"] == 0:
        hint = f"專案「{project}」" if project else "Sharepoint"
        return {
            "status": "empty",
            "content": f"在 {hint} 中找不到 Excel 檔案。",
            "data": data,
        }

    lines = [f"找到 {result['total']} 個 Excel 檔案："]
    if result["projects"]:
        lines.append(f"涵蓋專案：{', '.join(result['projects'])}")
    lines.append("")

    current_project = None
    for f in result["files"]:
        if f["project"] != current_project:
            current_project = f["project"]
            lines.append(f"【{current_project}】")
        lines.append(f"  - {f['file_name']}")
        lines.append(f"    路徑：{f['file_path']}")

    if result["total"] > 15:
        lines.append(f"\n（共 {result['total']} 個，以上顯示前 15 個）")

    return {"status": "ok", "content": "\n".join(lines), "data": data}


@tool
def list_files(project: Optional[str] = None, folder_hint: Optional[str] = None) -> str:
    """列出 Sharepoint 下的 Excel 檔案清單。當用戶問「有哪些文件」或「某專案下有什麼資料」時使用。
    無需任何參數也可以呼叫，會列出所有專案。

    Args:
        project: 專案名稱，例如 "Larnaca"（可選）
        folder_hint: 子資料夾關鍵字，例如 "Risk" 或 "Engineering"（可選）
    """
    return list_files_structured(project, folder_hint)["content"]


@tool
def query_excel(file_path: str,
                sheet_name: Optional[str] = None,
                filters: Optional[List[dict]] = None,
                aggregate: Optional[dict] = None,
                group_by: Optional[str] = None,
                select: Optional[List[str]] = None,
                lookup: Optional[List[str]] = None) -> str:
    """對已鎖定的 Excel 做「精確計算查詢」。凡是計數、找最大/最小、加總、平均、
    依某欄位篩選列、依某欄位分組統計、或查頂部 metadata 欄位的問題，都用這個工具，
    不要用 read_file 再自己數。工具會自動偵測表頭並用程式計算，結果精確、
    不會把關鍵字命中筆數誤當答案、也不會把空白模板列算進筆數。

    Args:
        file_path: Excel 完整路徑（必須已由 search 找到或使用者指定）
        sheet_name: Sheet 名稱（可選，省略時自動挑資料最多的 sheet）
        filters: 篩選條件清單，每項為 {"column": 欄名, "op": 運算, "value": 值}；
                 op 可為 eq/ne/contains/not_contains/gt/lt/gte/lte/not_empty。
                 例：[{"column":"Owner","op":"contains","value":"Rick"}]
        aggregate: 聚合 {"op": "count|max|min|sum|avg", "column": 欄名}；count 可省略 column。
                   例：算最高風險 → {"op":"max","column":"Risk Index"}
        group_by: 依此欄位分組計數，例："Risk Status"（會回傳每個狀態各幾筆）
        select: 只回傳這些欄位，例：["ID","Owner"]
        lookup: 查表格「頂部 metadata 區」的標籤對應值（這些值不在資料列中），
                傳標籤清單，例：["PjM","Date of Last Update","Contingency Budget"]

    使用範例：
      - 「Open 幾筆/Closed 幾筆」→ group_by="Risk Status"
      - 「Risk Index 最高哪筆」→ aggregate={"op":"max","column":"Risk Index"}
      - 「Rick 負責哪幾筆」→ filters=[{"column":"Owner","op":"contains","value":"Rick"}], select=["ID"]
      - 「有沒有 Opportunity 項目」→ filters=[{"column":"Risk or Opportunity","op":"eq","value":"Opportunity"}]
      - 「PjM 是誰/最後更新日期/Contingency Budget」→ lookup=["PjM","Date of Last Update","Contingency Budget"]
    """
    return query_excel_structured(
        file_path=file_path, sheet_name=sheet_name, filters=filters,
        aggregate=aggregate, group_by=group_by, select=select, lookup=lookup,
    )["content"]


def run_structured_tool(tool_name: str, args: dict) -> dict:
    """供 agent 使用的結構化工具入口；LangChain @tool wrapper 仍維持回傳文字。"""
    runners = {
        "search_filename": search_filename_structured,
        "search_content": search_content_structured,
        "read_file": read_file_structured,
        "read_excel_full": read_excel_full_structured,
        "list_files": list_files_structured,
        "query_excel": query_excel_structured,
    }
    fn = runners.get(tool_name)
    if fn is None:
        return {
            "status": "error",
            "content": f"工具 {tool_name} 不存在",
            "data": {"error": f"工具 {tool_name} 不存在"},
        }
    return fn(**args)


# 供 agent 使用的工具清單
from tools.pandas_tools import PANDAS_TOOLS  # noqa: E402
TOOLS = [search_filename, search_content, read_file, read_excel_full, list_files, query_excel,
         *PANDAS_TOOLS]
