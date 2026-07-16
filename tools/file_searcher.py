"""
工具3：在 Excel 內容中搜尋相關片段
輸入已讀取的結構化內容，找出與查詢最相關的部分
"""
from typing import List, Dict, Optional


def search_in_excel(excel_data: Dict, keywords: List[str], context_rows: int = 2) -> Dict:
    """
    在已讀取的 Excel 內容中搜尋關鍵字

    輸入：
        excel_data:   excel_reader.read_excel() 的回傳值
        keywords:     要搜尋的關鍵字清單
        context_rows: 命中列的上下幾列一起回傳（提供上下文）

    輸出：
        {
            "file_name": "QG0_cost.xlsx",
            "file_path": "...",
            "found": true,
            "total_hits": 5,
            "matched_keywords": ["cost", "QG0"],
            "results": [
                {
                    "sheet_name": "Cost Summary",
                    "hit_location": "B15",
                    "hit_value": "$3,200",
                    "matched_keyword": "cost",
                    "context": [
                        {"row_num": 13, "cells": [...]},
                        {"row_num": 14, "cells": [...]},  ← 命中列
                        {"row_num": 15, "cells": [...]}
                    ]
                },
                ...
            ]
        }
    """
    if not excel_data or not keywords:
        return _empty_result(excel_data)

    valid_keywords = [k.strip().lower() for k in keywords if k.strip()]
    if not valid_keywords:
        return _empty_result(excel_data)

    all_results = []
    matched_keywords = set()

    for sheet in excel_data.get("sheets", []):
        sheet_results = _search_in_sheet(sheet, valid_keywords, context_rows)
        for r in sheet_results:
            matched_keywords.add(r["matched_keyword"])
        all_results.extend(sheet_results)

    # 依相關性排序：精確匹配 > 包含匹配；命中多個關鍵字的優先
    all_results.sort(key=lambda x: (x["relevance_score"], -x["keyword_count"]))

    return {
        "file_name": excel_data.get("file_name"),
        "file_path": excel_data.get("file_path"),
        "found": len(all_results) > 0,
        "total_hits": len(all_results),
        "matched_keywords": list(matched_keywords),
        "results": all_results[:20]  # 最多回傳 20 筆
    }


def _search_in_sheet(sheet: Dict, keywords: List[str], context_rows: int) -> List[Dict]:
    """在單一 Sheet 中搜尋"""
    rows = sheet.get("rows", [])
    headers = sheet.get("headers", [])
    if not rows:
        return []

    row_index_map = {r["row_num"]: i for i, r in enumerate(rows)}

    # 取 reader 偵測出的表頭列作為欄位名稱參考；若沒有，再退回第一列。
    header_cells = sheet.get("header_cells") or []
    header_row = {"cells": header_cells} if header_cells else None
    if not header_row and sheet.get("header_row_num"):
        header_row = next(
            (r for r in rows if r.get("row_num") == sheet.get("header_row_num")),
            None
        )
    if not header_row:
        header_row = rows[0] if rows else None

    results = []
    seen_rows = set()  # 避免同一列因多個 keyword 重複加入

    for row_idx, row in enumerate(rows):
        row_num = row["row_num"]

        for cell in row.get("cells", []):
            cell_value = cell.get("value", "").lower()

            for kw in keywords:
                if kw not in cell_value:
                    continue

                # 同一列只記錄一次
                if row_num in seen_rows:
                    break
                seen_rows.add(row_num)

                # 相關性分數
                if cell_value == kw:
                    score = 1
                elif cell_value.startswith(kw):
                    score = 2
                elif len(cell_value) < 50:
                    score = 3
                else:
                    score = 4

                kw_count = sum(1 for k in keywords if k in cell_value)

                # 完整命中列的所有 cell（不只命中的那一格）
                full_hit_row = _row_to_record(row, header_row)

                # 上下文列
                context = _get_context_rows(rows, row_idx, context_rows, row_index_map)

                results.append({
                    "sheet_name": sheet["sheet_name"],
                    "hit_location": cell["location"],
                    "hit_value": cell["value"],
                    "matched_keyword": kw,
                    "keyword_count": kw_count,
                    "relevance_score": score,
                    "hit_row": full_hit_row,   # ← 新增：完整的一列資料
                    "context": context
                })
                break

    return results


def _row_to_record(row: Dict, header_row: Optional[Dict]) -> Dict:
    """
    把一列的 cells 轉成 {欄位名稱: 值} 的記錄格式
    如果有標頭列，用欄位名稱當 key；否則用儲存格位置當 key

    輸出範例：
    {
        "A": {"header": "ID",     "location": "A7", "value": "1"},
        "B": {"header": "Rank",   "location": "B7", "value": "High"},
        "D": {"header": "Status", "location": "D7", "value": "Closed"},
        "I": {"header": "Description", "location": "I7", "value": "LL from Rola MP..."}
    }
    """
    # 建立欄位字母 → 標頭名稱的映射
    col_to_header = {}
    if header_row:
        for cell in header_row.get("cells", []):
            col_to_header[cell["col"]] = cell["value"]

    record = {}
    for cell in row.get("cells", []):
        col = cell["col"]
        record[col] = {
            "header": col_to_header.get(col, col),  # 有標頭用標頭，沒有用欄位字母
            "location": cell["location"],
            "value": cell["value"]
        }
    return record


def _get_context_rows(rows: List[Dict], hit_idx: int, context_rows: int,
                      row_index_map: Dict) -> List[Dict]:
    """取命中列的上下文"""
    start = max(0, hit_idx - context_rows)
    end = min(len(rows), hit_idx + context_rows + 1)
    return rows[start:end]


def _empty_result(excel_data: Optional[Dict]) -> Dict:
    return {
        "file_name": excel_data.get("file_name") if excel_data else None,
        "file_path": excel_data.get("file_path") if excel_data else None,
        "found": False,
        "total_hits": 0,
        "matched_keywords": [],
        "results": []
    }


def format_results_for_ai(search_result: Dict, max_records: int = 5,
                           max_cols_per_record: int = 12) -> str:
    """
    將搜尋結果格式化成文字，讓 AI 能清楚讀懂每筆完整記錄

    輸出範例：
    【檔案】Larnaca_Risk_Management.xlsm
    【Sheet】RiskList，共 15 筆命中

    記錄 1（位置 D7，命中關鍵字：closed）
      ID          (A7) = 1
      Status      (D7) = Closed          ← 命中欄位
      Risk Index  (F7) = 10
      Description (I7) = LL from Rola MP in ZhuP...
    """
    if not search_result.get("found"):
        return f"在 {search_result.get('file_name')} 中未找到相關內容。"

    lines = []
    lines.append(f"【檔案】{search_result['file_name']}")
    lines.append(f"【命中關鍵字】{', '.join(search_result['matched_keywords'])}")
    total = search_result['total_hits']

    shown = min(max_records, len(search_result['results']))

    lines.append(f"【關鍵字命中列數】{total} 列含有關鍵字（含各欄位的部分匹配，勿直接當作業務數量）")
    if total > shown:
        lines.append(f"（以下顯示前 {shown} 列；若需精確計數，請使用不帶 keywords 的 read_file 讀取完整資料）")
    lines.append("")

    for i, result in enumerate(search_result["results"][:max_records], 1):
        lines.append(f"記錄 {i}（Sheet：{result['sheet_name']}，"
                     f"命中位置：{result['hit_location']}，"
                     f"命中關鍵字：{result['matched_keyword']}）")

        hit_row = result.get("hit_row", {})
        if hit_row:
            # 優先顯示：命中欄、非空非零的有意義欄位
            hit_loc = result["hit_location"]
            # 分兩組：命中欄優先，其他按欄位字母排序
            hit_fields = [(col, f) for col, f in hit_row.items() if f["location"] == hit_loc]
            other_fields = [(col, f) for col, f in sorted(hit_row.items())
                            if f["location"] != hit_loc and _is_meaningful(f["value"])]

            displayed = hit_fields + other_fields
            displayed = displayed[:max_cols_per_record]

            for col, field in displayed:
                marker = " ← 命中" if field["location"] == hit_loc else ""
                # 截斷過長的值
                val = str(field["value"])
                if len(val) > 80:
                    val = val[:80] + "…"
                lines.append(f"  {field['header']:<20} ({field['location']}) = {val}{marker}")
        else:
            for row in result.get("context", []):
                row_str = "  " + " | ".join(
                    f"{c['location']}={c['value']}" for c in row["cells"]
                )
                lines.append(row_str)

        lines.append("")

    return "\n".join(lines)


def _is_meaningful(value: str) -> bool:
    """判斷欄位值是否值得顯示（過濾空值、零值、技術性雜訊）"""
    if not value or str(value).strip() in ("", "0", "0.0", "None", "-"):
        return False
    # 跳過太長的技術性字串（如 UUID、代碼）
    v = str(value).strip()
    if len(v) > 100:
        return False
    return True


if __name__ == "__main__":
    # 快速測試
    import sys
    import os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools.excel_reader import read_excel

    if len(sys.argv) > 2:
        path = sys.argv[1]
        keywords = sys.argv[2:]
        print(f"搜尋 {path} 中的關鍵字：{keywords}")
        data = read_excel(path)
        if data:
            result = search_in_excel(data, keywords)
            print(format_results_for_ai(result))
    else:
        print("用法：python file_searcher.py <Excel路徑> <關鍵字1> <關鍵字2> ...")
