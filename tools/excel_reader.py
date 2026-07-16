"""
工具2：讀取 Excel 檔案內容
用 openpyxl 讀取 .xlsx/.xlsm，並用 xlrd 讀取舊版 .xls，回傳結構化內容
"""
import datetime
import os
import re
import openpyxl
from typing import List, Dict, Optional
from config import MAX_ROWS_PER_SHEET, MAX_SHEETS_PER_FILE, MAX_CELL_VALUE_LEN

try:
    import xlrd
except ImportError:  # pragma: no cover - production environment currently has xlrd
    xlrd = None


FULL_READ_CELL_LIMIT = 6000
FULL_READ_CELL_VALUE_LEN = 1000


def read_excel(file_path: str) -> Optional[Dict]:
    """
    讀取 Excel 檔案，回傳結構化內容

    輸入：
        file_path: Excel 檔案的完整路徑

    輸出：
        {
            "file_name": "QG0_cost.xlsx",
            "file_path": "/path/to/file.xlsx",
            "sheets": [
                {
                    "sheet_name": "Cost Summary",
                    "headers": ["項目", "金額", "負責人"],
                    "rows": [
                        {
                            "row_num": 2,
                            "cells": [
                                {"col": "A", "location": "A2", "value": "Hardware"},
                                {"col": "B", "location": "B2", "value": "$1,200"},
                                ...
                            ]
                        },
                        ...
                    ],
                    "total_rows": 50
                },
                ...
            ],
            "total_sheets": 3,
            "error": null
        }
        失敗時回傳 None
    """
    if not os.path.exists(file_path):
        print(f"[excel_reader] 檔案不存在：{file_path}")
        return None

    try:
        if _is_legacy_xls(file_path):
            return _read_excel_xls(file_path)

        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        sheet_names = wb.sheetnames[:MAX_SHEETS_PER_FILE]

        sheets_data = []
        for sheet_name in sheet_names:
            ws = wb[sheet_name]
            sheet_data = _read_sheet(ws, sheet_name)
            if sheet_data:
                sheets_data.append(sheet_data)

        wb.close()

        return {
            "file_name": os.path.basename(file_path),
            "file_path": file_path,
            "sheets": sheets_data,
            "total_sheets": len(sheets_data),
            "error": None
        }

    except Exception as e:
        print(f"[excel_reader] 讀取失敗 {file_path}: {e}")
        return {
            "file_name": os.path.basename(file_path),
            "file_path": file_path,
            "sheets": [],
            "total_sheets": 0,
            "error": str(e)
        }


def _read_sheet(ws, sheet_name: str) -> Optional[Dict]:
    """讀取單一 Sheet 的內容"""
    rows_data = []
    headers = []
    row_count = 0

    for actual_row_num, row in enumerate(ws.iter_rows(max_row=MAX_ROWS_PER_SHEET), start=1):
        cells_in_row = []
        for col_idx, cell in enumerate(row, start=1):
            if cell.value is None:
                continue

            value = str(cell.value).strip()
            if not value or value == 'None':
                continue

            # 截斷過長的值
            if len(value) > MAX_CELL_VALUE_LEN:
                value = value[:MAX_CELL_VALUE_LEN] + "..."

            col_letter = openpyxl.utils.get_column_letter(col_idx)
            cells_in_row.append({
                "col": col_letter,
                "location": f"{col_letter}{actual_row_num}",
                "value": value
            })

        if cells_in_row:
            # 第一列當作欄位標頭
            if row_count == 0:
                headers = [c["value"] for c in cells_in_row]

            rows_data.append({
                "row_num": actual_row_num,
                "cells": cells_in_row
            })
            row_count += 1

    if not rows_data:
        return None

    header_row = _detect_header_row(rows_data) or rows_data[0]
    headers = [c["value"] for c in header_row.get("cells", [])]

    return {
        "sheet_name": sheet_name,
        "headers": headers,
        "header_row_num": header_row.get("row_num"),
        "header_cells": header_row.get("cells", []),
        "rows": rows_data,
        "total_rows": row_count
    }


def get_sheet_summary(file_path: str) -> Optional[Dict]:
    """
    只讀取檔案的摘要資訊（Sheet 名稱 + 欄位標頭），不讀全部資料
    用於快速判斷這個檔案是否值得深入讀取

    輸出：
        {
            "file_name": "QG0_cost.xlsx",
            "sheets": [
                {
                    "sheet_name": "Cost Summary",
                    "headers": ["項目", "金額", "負責人"],
                    "total_rows": 50
                }
            ]
        }
    """
    if not os.path.exists(file_path):
        return None

    if _is_legacy_xls(file_path):
        return _get_sheet_summary_xls(file_path)

    try:
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        sheet_names = wb.sheetnames[:MAX_SHEETS_PER_FILE]

        sheets_summary = []
        for sheet_name in sheet_names:
            ws = wb[sheet_name]
            headers = []
            total_rows = 0

            for i, row in enumerate(ws.iter_rows(max_row=MAX_ROWS_PER_SHEET)):
                if i == 0:
                    # 讀第一列作為標頭
                    headers = [
                        str(cell.value).strip()
                        for cell in row
                        if cell.value is not None and str(cell.value).strip()
                    ]
                # 計算非空列數
                if any(cell.value is not None for cell in row):
                    total_rows += 1

            if headers or total_rows > 0:
                sheets_summary.append({
                    "sheet_name": sheet_name,
                    "headers": headers,
                    "total_rows": total_rows
                })

        wb.close()

        return {
            "file_name": os.path.basename(file_path),
            "file_path": file_path,
            "sheets": sheets_summary
        }

    except Exception as e:
        print(f"[excel_reader] 讀取摘要失敗 {file_path}: {e}")
        return None


SHEET_MAP_MODE_LABEL = "Sheet 結構地圖"


def build_sheet_map(file_path: str) -> Optional[Dict]:
    """產生「Sheet 結構地圖」：只含每個 Sheet 的名稱、列數、表頭，不含資料列。
    供兩階段讀取的 Stage 1 使用（先給結構，再依問題鎖定 sheet/範圍深讀）。"""
    summary = get_sheet_summary(file_path)
    if not summary:
        return None
    sheets = summary.get("sheets", [])
    return {
        "file_name": summary.get("file_name", os.path.basename(file_path)),
        "file_path": summary.get("file_path", file_path),
        "sheets": sheets,
        "sheet_count": len(sheets),
        "total_rows": sum(s.get("total_rows", 0) for s in sheets),
    }


def format_sheet_map_text(sheet_map: Dict) -> str:
    """把 Sheet 結構地圖格式化成給 LLM 的文字（含下一步指示）。"""
    lines = [
        f"【檔案】{sheet_map['file_name']}",
        f"【路徑】{sheet_map['file_path']}",
        f"【讀取模式】{SHEET_MAP_MODE_LABEL}",
        f"【Sheet 數】{sheet_map['sheet_count']}",
        "",
        "【Sheet 結構】（僅結構，未含資料列）",
    ]
    for idx, s in enumerate(sheet_map.get("sheets", []), 1):
        headers = [h for h in (s.get("headers") or []) if h]
        head_preview = " | ".join(headers[:12])
        more = f"（另有 {len(headers) - 12} 欄）" if len(headers) > 12 else ""
        suffix = f"｜欄位：{head_preview}{more}" if head_preview else ""
        lines.append(f"{idx}. {s.get('sheet_name', '')}｜約 {s.get('total_rows', 0)} 列{suffix}")
    lines.append("")
    lines.append(
        "【下一步】此檔案較大，已先回傳結構（未含資料列）。請依問題用 "
        'read_excel_full(file_path, sheet_name="要讀的Sheet") 深入讀取該 Sheet 的完整內容；'
        "若該 Sheet 列數很多，再加上 start_row / end_row 鎖定範圍。"
    )
    return "\n".join(lines)


def read_targeted_rows(file_path: str, hits: List[Dict], context: int = 3) -> Optional[Dict]:
    """
    定點讀取：只讀 SQL 命中的列 + 前後幾列
    不受 MAX_ROWS_PER_SHEET 限制，答案在第 5000 列也能讀到

    輸入：
        file_path: Excel 檔案路徑
        hits:      sql_search 回傳的 hits 清單
                   [{"sheet_name": "Sheet1", "row_num": 1523, ...}, ...]
        context:   命中列前後各取幾列

    輸出：與 read_excel() 相同的結構，但只包含命中區域的列
    """
    if not os.path.exists(file_path) or not hits:
        return None

    if _is_legacy_xls(file_path):
        return _read_targeted_rows_xls(file_path, hits, context)

    # 依 sheet 分組，計算每個 sheet 需要讀哪些列
    sheet_target_rows: Dict[str, set] = {}
    for hit in hits:
        sheet = hit["sheet_name"]
        row = hit["row_num"]
        if sheet not in sheet_target_rows:
            sheet_target_rows[sheet] = set()
        # 加入命中列 + 上下文範圍
        for r in range(max(1, row - context), row + context + 1):
            sheet_target_rows[sheet].add(r)

    try:
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        sheets_data = []

        for sheet_name, target_rows in sheet_target_rows.items():
            if sheet_name not in wb.sheetnames:
                continue

            ws = wb[sheet_name]
            min_row = min(target_rows)
            max_row = max(target_rows)

            rows_data = []
            headers = []

            header_probe_rows = []
            probe_max = min(ws.max_row, 50)
            for actual_probe_row, row in enumerate(
                ws.iter_rows(min_row=1, max_row=probe_max), start=1
            ):
                probe_cells = []
                for col_idx, cell in enumerate(row, start=1):
                    value = _format_openpyxl_value(cell.value)
                    if value:
                        probe_cells.append(_cell_dict(col_idx, actual_probe_row, value))
                if probe_cells:
                    header_probe_rows.append({
                        "row_num": actual_probe_row,
                        "cells": probe_cells
                    })

            header_row = _detect_header_row(header_probe_rows) if header_probe_rows else None
            header_cells = header_row.get("cells", []) if header_row else []
            header_row_num = header_row.get("row_num") if header_row else None
            headers = [c["value"] for c in header_cells]

            for actual_row_num, row in enumerate(
                ws.iter_rows(min_row=min_row, max_row=max_row), start=min_row
            ):
                if actual_row_num not in target_rows:
                    continue

                cells_in_row = []
                for col_idx, cell in enumerate(row, start=1):
                    if cell.value is None:
                        continue
                    value = str(cell.value).strip()
                    if not value or value == 'None':
                        continue
                    if len(value) > MAX_CELL_VALUE_LEN:
                        value = value[:MAX_CELL_VALUE_LEN] + "..."
                    col_letter = openpyxl.utils.get_column_letter(col_idx)
                    cells_in_row.append({
                        "col": col_letter,
                        "location": f"{col_letter}{actual_row_num}",
                        "value": value
                    })

                if cells_in_row:
                    if not headers and not rows_data:
                        headers = [c["value"] for c in cells_in_row]
                    rows_data.append({
                        "row_num": actual_row_num,
                        "cells": cells_in_row
                    })

            if rows_data:
                sheets_data.append({
                    "sheet_name": sheet_name,
                    "headers": headers,
                    "header_row_num": header_row_num,
                    "header_cells": header_cells,
                    "rows": rows_data,
                    "total_rows": len(rows_data)
                })

        wb.close()

        return {
            "file_name": os.path.basename(file_path),
            "file_path": file_path,
            "sheets": sheets_data,
            "total_sheets": len(sheets_data),
            "error": None
        }

    except Exception as e:
        print(f"[excel_reader] 定點讀取失敗 {file_path}: {e}")
        return None


def read_excel_full_text(file_path: str, sheet_name: Optional[str] = None,
                         start_row: Optional[int] = None,
                         end_row: Optional[int] = None,
                         max_cells: int = FULL_READ_CELL_LIMIT) -> str:
    """
    完整讀取 Excel，輸出保留 sheet / row / column 位置的文字。

    這個函式用於 agent 的完整文件解析工具：
    - .xls 走 xlrd
    - .xlsx/.xlsm 走 openpyxl
    - 不假設第一列是表頭
    - 保留 cell 位置與所有非空白欄位
    - 用 max_cells 避免巨大 Excel 一次塞爆 LLM context
    """
    if not os.path.exists(file_path):
        return f"檔案不存在：{file_path}"

    if start_row is not None and start_row < 1:
        start_row = 1
    if end_row is not None and start_row is not None and end_row < start_row:
        return "讀取範圍錯誤：end_row 不可小於 start_row"

    try:
        if _is_legacy_xls(file_path):
            return _read_excel_full_text_xls(file_path, sheet_name, start_row, end_row, max_cells)
        return _read_excel_full_text_openpyxl(file_path, sheet_name, start_row, end_row, max_cells)
    except Exception as e:
        return f"讀取失敗：{file_path}\n錯誤：{e}"


def _is_legacy_xls(file_path: str) -> bool:
    return os.path.splitext(file_path)[1].lower() == ".xls"


def _require_xlrd():
    if xlrd is None:
        raise RuntimeError("缺少 xlrd，無法讀取舊版 .xls 檔案")


def _open_xls_workbook(file_path: str, formatting_info: bool = False):
    _require_xlrd()
    try:
        return xlrd.open_workbook(file_path, formatting_info=formatting_info)
    except Exception:
        if formatting_info:
            return xlrd.open_workbook(file_path, formatting_info=False)
        raise


def _clip_text(value: str, max_len: int = MAX_CELL_VALUE_LEN) -> str:
    if len(value) > max_len:
        return value[:max_len] + "..."
    return value


def _format_datetime(value) -> str:
    if isinstance(value, datetime.datetime):
        if value.time() == datetime.time():
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, datetime.date):
        return value.isoformat()
    return str(value)


def _format_openpyxl_value(value, max_len: int = MAX_CELL_VALUE_LEN) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime.datetime, datetime.date)):
        return _format_datetime(value)
    text = str(value).strip()
    if not text or text == "None":
        return ""
    return _clip_text(text, max_len)


def _format_xlrd_cell(book, cell, max_len: int = MAX_CELL_VALUE_LEN) -> str:
    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
        return ""

    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            value = xlrd.xldate_as_datetime(cell.value, book.datemode)
            return _format_datetime(value)
        except Exception:
            return _clip_text(str(cell.value).strip(), max_len)

    if cell.ctype == xlrd.XL_CELL_NUMBER:
        value = cell.value
        if float(value).is_integer():
            return str(int(value))
        return _clip_text(str(value).strip(), max_len)

    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "TRUE" if cell.value else "FALSE"

    if cell.ctype == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(cell.value, f"#ERR{cell.value}")

    text = str(cell.value).strip()
    if not text or text == "None":
        return ""
    return _clip_text(text, max_len)


def _cell_dict(col_idx: int, row_num: int, value: str) -> Dict:
    col_letter = openpyxl.utils.get_column_letter(col_idx)
    return {
        "col": col_letter,
        "location": f"{col_letter}{row_num}",
        "value": value
    }


def _read_xls_row_cells(book, sh, row_idx: int,
                        max_len: int = MAX_CELL_VALUE_LEN) -> List[Dict]:
    cells = []
    for col_idx in range(sh.ncols):
        value = _format_xlrd_cell(book, sh.cell(row_idx, col_idx), max_len=max_len)
        if value:
            cells.append(_cell_dict(col_idx + 1, row_idx + 1, value))
    return cells


def _read_excel_xls(file_path: str) -> Optional[Dict]:
    book = _open_xls_workbook(file_path, formatting_info=False)
    sheets_data = []

    for sheet_name in book.sheet_names()[:MAX_SHEETS_PER_FILE]:
        sh = book.sheet_by_name(sheet_name)
        rows_data = []
        headers = []

        max_rows = min(sh.nrows, MAX_ROWS_PER_SHEET)
        for row_idx in range(max_rows):
            cells_in_row = _read_xls_row_cells(book, sh, row_idx)
            if not cells_in_row:
                continue
            if not headers:
                headers = [c["value"] for c in cells_in_row]
            rows_data.append({
                "row_num": row_idx + 1,
                "cells": cells_in_row
            })

        if rows_data:
            header_row = _detect_header_row(rows_data) or rows_data[0]
            headers = [c["value"] for c in header_row.get("cells", [])]
            sheets_data.append({
                "sheet_name": sheet_name,
                "headers": headers,
                "header_row_num": header_row.get("row_num"),
                "header_cells": header_row.get("cells", []),
                "rows": rows_data,
                "total_rows": len(rows_data)
            })

    return {
        "file_name": os.path.basename(file_path),
        "file_path": file_path,
        "sheets": sheets_data,
        "total_sheets": len(sheets_data),
        "error": None
    }


def _get_sheet_summary_xls(file_path: str) -> Optional[Dict]:
    try:
        book = _open_xls_workbook(file_path, formatting_info=False)
        sheets_summary = []

        for sheet_name in book.sheet_names()[:MAX_SHEETS_PER_FILE]:
            sh = book.sheet_by_name(sheet_name)
            headers = []
            total_rows = 0
            max_rows = min(sh.nrows, MAX_ROWS_PER_SHEET)

            for row_idx in range(max_rows):
                cells = _read_xls_row_cells(book, sh, row_idx)
                if cells:
                    total_rows += 1
                    if not headers:
                        headers = [c["value"] for c in cells]

            if headers or total_rows > 0:
                sheets_summary.append({
                    "sheet_name": sheet_name,
                    "headers": headers,
                    "total_rows": total_rows
                })

        return {
            "file_name": os.path.basename(file_path),
            "file_path": file_path,
            "sheets": sheets_summary
        }

    except Exception as e:
        print(f"[excel_reader] .xls 摘要讀取失敗 {file_path}: {e}")
        return None


def _read_targeted_rows_xls(file_path: str, hits: List[Dict], context: int = 3) -> Optional[Dict]:
    sheet_target_rows: Dict[str, set] = {}
    for hit in hits:
        sheet = hit["sheet_name"]
        row = hit["row_num"]
        sheet_target_rows.setdefault(sheet, set())
        for r in range(max(1, row - context), row + context + 1):
            sheet_target_rows[sheet].add(r)

    try:
        book = _open_xls_workbook(file_path, formatting_info=False)
        sheets_data = []

        for sheet_name, target_rows in sheet_target_rows.items():
            if sheet_name not in book.sheet_names():
                continue

            sh = book.sheet_by_name(sheet_name)
            rows_data = []
            header_probe_rows = []
            for probe_row_idx in range(min(sh.nrows, 50)):
                probe_cells = _read_xls_row_cells(book, sh, probe_row_idx)
                if probe_cells:
                    header_probe_rows.append({
                        "row_num": probe_row_idx + 1,
                        "cells": probe_cells
                    })
            header_row = _detect_header_row(header_probe_rows) if header_probe_rows else None
            header_cells = header_row.get("cells", []) if header_row else []
            header_row_num = header_row.get("row_num") if header_row else None
            headers = [c["value"] for c in header_cells]

            for actual_row_num in sorted(target_rows):
                if actual_row_num < 1 or actual_row_num > sh.nrows:
                    continue
                cells_in_row = _read_xls_row_cells(book, sh, actual_row_num - 1)
                if cells_in_row:
                    if not headers and not rows_data:
                        headers = [c["value"] for c in cells_in_row]
                    rows_data.append({
                        "row_num": actual_row_num,
                        "cells": cells_in_row
                    })

            if rows_data:
                sheets_data.append({
                    "sheet_name": sheet_name,
                    "headers": headers,
                    "header_row_num": header_row_num,
                    "header_cells": header_cells,
                    "rows": rows_data,
                    "total_rows": len(rows_data)
                })

        return {
            "file_name": os.path.basename(file_path),
            "file_path": file_path,
            "sheets": sheets_data,
            "total_sheets": len(sheets_data),
            "error": None
        }

    except Exception as e:
        print(f"[excel_reader] .xls 定點讀取失敗 {file_path}: {e}")
        return None


def _range_label(min_row: Optional[int], min_col: Optional[int],
                 max_row: Optional[int], max_col: Optional[int]) -> str:
    if not min_row or not min_col or not max_row or not max_col:
        return "無非空白儲存格"
    start = f"{openpyxl.utils.get_column_letter(min_col)}{min_row}"
    end = f"{openpyxl.utils.get_column_letter(max_col)}{max_row}"
    return f"{start}:{end}"


_HEADER_KEYWORDS = (
    "id", "date", "status", "risk", "opportunity", "category", "owner",
    "description", "probability", "impact", "index", "plan", "remarks",
    "name", "function", "role", "amount", "budget", "cost"
)
# 用 word-boundary 比對，避免短關鍵字（如 "id"）誤命中一般英文字
# （"did"/"provide"/"guide" 都含 substring "id"，會讓資料列誤判成表頭）。
_HEADER_KEYWORD_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k) for k in _HEADER_KEYWORDS) + r")\b"
)


def _detect_header_row(row_entries: List[Dict]) -> Optional[Dict]:
    best = None
    best_score = 0

    for row in row_entries:
        cells = row.get("cells", [])
        if len(cells) < 2:
            continue
        values = [str(c["value"]).strip().lower() for c in cells]
        keyword_hits = sum(
            1 for value in values if _HEADER_KEYWORD_RE.search(value)
        )
        short_text_hits = sum(1 for value in values if len(value) <= 40)
        score = len(cells) + keyword_hits * 3 + min(short_text_hits, 8)
        if score > best_score:
            best_score = score
            best = row

    return best


# 模板/垃圾列偵測：判斷一列有幾個「有意義」的格子（排除索引欄與空殼骨架值）。
# 用來擋掉「只剩預填 ID + 空白 IF:/THEN: 殼 + 重複圖例文字」這種非資料列。
_INDEX_HEADER_NAMES = {"id", "#", "no", "no.", "序號", "項次", "編號", "item", "項目"}
_SCAFFOLD_RE = re.compile(r"(if|then|causing|else|because)\s*[:：]", re.IGNORECASE)


def _is_scaffold_value(value: str) -> bool:
    """值若只是 IF:/THEN:/CAUSING: 之類的空白骨架（沒有實際內容）→ 視為空殼。"""
    stripped = _SCAFFOLD_RE.sub("", str(value or ""))
    return re.sub(r"\s+", "", stripped) == ""


def _index_columns(colmap: Dict[str, str]) -> set:
    """找出索引欄（ID / # / Item 等）的欄位字母，這些欄即使有值也不算「有意義內容」。"""
    return {col for col, name in colmap.items()
            if str(name).strip().lower() in _INDEX_HEADER_NAMES}


def _meaningful_cell_count(cells: List[Dict], id_cols: set) -> int:
    """一列裡『有意義』的格數：排除索引欄、排除空殼骨架值。"""
    return sum(
        1 for c in cells
        if c.get("col") not in id_cols and not _is_scaffold_value(c.get("value", ""))
    )


def _format_full_output(file_path: str, engine: str, sheet_payloads: List[Dict],
                        total_sheets: int, max_cells: int, truncated: bool) -> str:
    lines = [
        f"【檔案】{os.path.basename(file_path)}",
        f"【路徑】{file_path}",
        f"【讀取模式】完整 Excel 解析",
        f"【解析器】{engine}",
        f"【Sheet 數】{total_sheets}",
        ""
    ]

    total_written = 0
    for payload in sheet_payloads:
        lines.append(f"=== Sheet：{payload['sheet_name']} ===")
        lines.append(
            f"尺寸：{payload['nrows']} 列 x {payload['ncols']} 欄；"
            f"輸出非空白 cells：{payload['nonempty_cells']}；"
            f"非空白範圍：{payload['bounds']}"
        )

        if payload.get("merged_cells"):
            lines.append("合併儲存格：" + ", ".join(payload["merged_cells"][:12]))
            if len(payload["merged_cells"]) > 12:
                lines.append(f"合併儲存格另有 {len(payload['merged_cells']) - 12} 個未列出")

        # 偵測到表頭 → 用欄名標註每一列、並排除表頭下方的空白模板列；
        # 偵測不到（自由格式/metadata sheet）→ colmap 為空，退回原始「座標=值」輸出。
        header = payload.get("header")
        colmap = {}
        header_row_num = None
        if header:
            header_row_num = header.get("row_num")
            colmap = {c["col"]: str(c["value"]).strip() for c in header.get("cells", [])}
            preview = " | ".join(f"{c['value']}" for c in header["cells"][:20])
            lines.append(f"表頭（R{header_row_num}）：{preview}")

        # 模板/垃圾列判斷：表頭下方、「有意義格數」填不到表頭欄位 25%（最少 2）的列跳過。
        # 有意義格數 = 排除索引欄(ID/#/Item) + 排除空殼骨架值(IF:/THEN:)，
        # 才能擋掉「只剩預填 ID + 空白 IF: 殼 + 重複圖例文字」這種非資料列（87 筆幻覺來源）。
        data_min_cells = max(2, round(len(colmap) * 0.25)) if colmap else 0
        id_cols = _index_columns(colmap)

        skipped_template = 0
        for row in payload["rows"]:
            cells = row["cells"]
            if (colmap and header_row_num is not None and row["row_num"] > header_row_num
                    and _meaningful_cell_count(cells, id_cols) < data_min_cells):
                skipped_template += 1
                continue
            # 欄名標註只套在表頭列(含)以下；表頭上方的 metadata 區保持原始座標，
            # 否則會把「PjM 值」之類誤標成表格欄名（如 Owner=...）。
            if colmap and header_row_num is not None and row["row_num"] >= header_row_num:
                parts = [f"{colmap.get(c['col'], c['location'])}={c['value']}" for c in cells]
            else:
                parts = [f"{c['location']}={c['value']}" for c in cells]
            lines.append(f"R{row['row_num']}: " + " | ".join(parts))
            total_written += len(cells)
            if total_written >= max_cells:
                truncated = True
                break
        if skipped_template:
            lines.append(f"（已略過 {skipped_template} 個空白模板列）")
        lines.append("")
        if truncated:
            break

    if truncated:
        lines.append(
            f"【注意】內容超過 {max_cells} 個非空白 cells，已停止輸出。"
            "請指定 sheet_name/start_row/end_row 分段讀取。"
        )

    return "\n".join(lines).rstrip()


def _merged_range_label(min_row: int, min_col: int, max_row: int, max_col: int) -> str:
    start = f"{openpyxl.utils.get_column_letter(min_col)}{min_row}"
    end = f"{openpyxl.utils.get_column_letter(max_col)}{max_row}"
    return start if start == end else f"{start}:{end}"


def _read_excel_full_text_xls(file_path: str, sheet_name: Optional[str],
                              start_row: Optional[int], end_row: Optional[int],
                              max_cells: int) -> str:
    book = _open_xls_workbook(file_path, formatting_info=True)
    names = book.sheet_names()
    selected = [sheet_name] if sheet_name else names
    sheet_payloads = []
    total_cells = 0
    truncated = False

    for name in selected:
        if name not in names:
            continue
        sh = book.sheet_by_name(name)
        row_first = start_row or 1
        row_last = min(end_row or sh.nrows, sh.nrows)
        rows = []
        min_r = min_c = None
        max_r = max_c = None
        nonempty = 0

        for actual_row in range(row_first, row_last + 1):
            if actual_row < 1 or actual_row > sh.nrows:
                continue
            cells = _read_xls_row_cells(
                book, sh, actual_row - 1, max_len=FULL_READ_CELL_VALUE_LEN
            )
            if not cells:
                continue

            rows.append({"row_num": actual_row, "cells": cells})
            for cell in cells:
                col_idx = openpyxl.utils.column_index_from_string(cell["col"])
                min_r = actual_row if min_r is None else min(min_r, actual_row)
                max_r = actual_row if max_r is None else max(max_r, actual_row)
                min_c = col_idx if min_c is None else min(min_c, col_idx)
                max_c = col_idx if max_c is None else max(max_c, col_idx)
            nonempty += len(cells)
            total_cells += len(cells)
            if total_cells >= max_cells:
                truncated = True
                break

        merged = [
            _merged_range_label(rlo + 1, clo + 1, rhi, chi)
            for rlo, rhi, clo, chi in getattr(sh, "merged_cells", [])
        ]
        sheet_payloads.append({
            "sheet_name": name,
            "nrows": sh.nrows,
            "ncols": sh.ncols,
            "nonempty_cells": nonempty,
            "bounds": _range_label(min_r, min_c, max_r, max_c),
            "merged_cells": merged,
            "header": _detect_header_row(rows),
            "rows": rows
        })
        if truncated:
            break

    if sheet_name and not sheet_payloads:
        return f"找不到 Sheet：{sheet_name}"

    return _format_full_output(file_path, "xlrd (.xls)", sheet_payloads, len(names), max_cells, truncated)


def _read_excel_full_text_openpyxl(file_path: str, sheet_name: Optional[str],
                                   start_row: Optional[int], end_row: Optional[int],
                                   max_cells: int) -> str:
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    names = wb.sheetnames
    selected = [sheet_name] if sheet_name else names
    sheet_payloads = []
    total_cells = 0
    truncated = False

    for name in selected:
        if name not in names:
            continue
        ws = wb[name]
        row_first = start_row or 1
        row_last = min(end_row or ws.max_row, ws.max_row)
        rows = []
        min_r = min_c = None
        max_r = max_c = None
        nonempty = 0

        for actual_row_num, row in enumerate(
            ws.iter_rows(min_row=row_first, max_row=row_last), start=row_first
        ):
            cells = []
            for col_idx, cell in enumerate(row, start=1):
                value = _format_openpyxl_value(cell.value, max_len=FULL_READ_CELL_VALUE_LEN)
                if not value:
                    continue
                cells.append(_cell_dict(col_idx, actual_row_num, value))
                min_r = actual_row_num if min_r is None else min(min_r, actual_row_num)
                max_r = actual_row_num if max_r is None else max(max_r, actual_row_num)
                min_c = col_idx if min_c is None else min(min_c, col_idx)
                max_c = col_idx if max_c is None else max(max_c, col_idx)

            if cells:
                rows.append({"row_num": actual_row_num, "cells": cells})
                nonempty += len(cells)
                total_cells += len(cells)
                if total_cells >= max_cells:
                    truncated = True
                    break

        sheet_payloads.append({
            "sheet_name": name,
            "nrows": ws.max_row,
            "ncols": ws.max_column,
            "nonempty_cells": nonempty,
            "bounds": _range_label(min_r, min_c, max_r, max_c),
            "merged_cells": [],
            "header": _detect_header_row(rows),
            "rows": rows
        })
        if truncated:
            break

    wb.close()

    if sheet_name and not sheet_payloads:
        return f"找不到 Sheet：{sheet_name}"

    return _format_full_output(file_path, "openpyxl (.xlsx/.xlsm)", sheet_payloads, len(names), max_cells, truncated)


if __name__ == "__main__":
    import sys
    # 快速測試：python excel_reader.py <檔案路徑>
    if len(sys.argv) > 1:
        path = sys.argv[1]
        summary = get_sheet_summary(path)
        if summary:
            print(f"檔案：{summary['file_name']}")
            for s in summary['sheets']:
                print(f"  Sheet：{s['sheet_name']} ({s['total_rows']} 列)")
                print(f"  標頭：{s['headers']}")
    else:
        print("用法：python excel_reader.py <Excel檔案路徑>")
