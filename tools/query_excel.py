"""
工具：query_excel —— 對 Excel 做「確定性」結構化查詢（PAL 思想）

動機：read_file/read_excel_full 把命中的列丟給 LLM「用眼睛數/找最值」，
      導致計數、找最大值、篩選類問題嚴重出錯（命中數≠答案、幻覺筆數）。
      本工具改為：從既有的 cells 資料表重建表格 → 偵測表頭 → 用程式做
      filter / count / max / min / sum / avg / group_by，結果確定性正確。

資料來源：沿用既有 MariaDB 的 cells 表（file_id, sheet_name, row_num, col_num, value），
          不需要任何重新匯入。
"""
import re
import mysql.connector
from mysql.connector import Error
from collections import defaultdict, Counter
from typing import List, Dict, Optional
from openpyxl.utils import get_column_letter

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import DB_CONFIG
from tools.excel_reader import _detect_header_row

NUMERIC_OPS = {"sum", "max", "min", "avg"}
FILTER_OPS = {"eq", "ne", "contains", "not_contains", "gt", "lt", "gte", "lte", "not_empty"}


# ── DB 讀取與表格重建 ──────────────────────────────────────────────
def _connect():
    return mysql.connector.connect(**DB_CONFIG)


def _resolve_file_id(cursor, file_path: str) -> Optional[int]:
    cursor.execute("SELECT file_id FROM files WHERE file_path = %s LIMIT 1", (file_path,))
    r = cursor.fetchone()
    if r:
        return r["file_id"]
    # 退而求其次：用檔名比對
    cursor.execute("SELECT file_id FROM files WHERE file_name = %s LIMIT 1",
                   (os.path.basename(file_path),))
    r = cursor.fetchone()
    return r["file_id"] if r else None


def _load_sheet_grid(cursor, file_id: int, sheet_name: Optional[str]):
    """回傳 (sheet_name, grid)；grid[row_num][col_num] = value。
    sheet_name=None 時，自動挑「資料列最多」的 sheet。"""
    cursor.execute(
        "SELECT sheet_name, row_num, col_num, value FROM cells WHERE file_id=%s", (file_id,))
    rows = cursor.fetchall()
    by_sheet: Dict[str, Dict[int, Dict[int, str]]] = defaultdict(lambda: defaultdict(dict))
    for c in rows:
        if c["col_num"] is None or c["row_num"] is None:
            continue
        if c["value"] in (None, ""):
            continue
        by_sheet[c["sheet_name"]][c["row_num"]][c["col_num"]] = c["value"]

    if not by_sheet:
        return None, None, list(by_sheet.keys())

    if sheet_name and sheet_name in by_sheet:
        return sheet_name, by_sheet[sheet_name], list(by_sheet.keys())
    # 自動挑資料列最多的 sheet
    best = max(by_sheet.items(), key=lambda kv: len(kv[1]))
    return best[0], best[1], list(by_sheet.keys())


def _detect_header(grid: Dict[int, Dict[int, str]]):
    """用 excel_reader 的啟發式偵測表頭列，回傳 (header_row_num, {col_num: 欄名})。"""
    # 組成 _detect_header_row 需要的格式
    row_entries = []
    for row_num in sorted(grid.keys())[:50]:   # 只探前 50 列
        cells = [{"value": v, "col": col} for col, v in sorted(grid[row_num].items())]
        if cells:
            row_entries.append({"row_num": row_num, "cells": cells})
    header = _detect_header_row(row_entries)
    if not header:
        return None, {}
    colmap = {c["col"]: str(c["value"]).strip() for c in header["cells"]}
    return header["row_num"], colmap


def _build_records(grid, header_row_num, colmap):
    """表頭列之後的資料列轉成 [{row_num, data:{欄名:值}, nonempty}]。"""
    records = []
    for row_num in sorted(grid.keys()):
        if row_num <= header_row_num:
            continue
        rowvals = grid[row_num]
        data = {colmap[col]: v for col, v in rowvals.items() if col in colmap}
        if not rowvals:
            continue
        records.append({"row_num": row_num, "data": data, "nonempty": len(rowvals)})
    return records


# ── 欄位匹配與運算 ─────────────────────────────────────────────────
def _norm(s): return re.sub(r"\s+", "", str(s or "").lower())


def _match_column(colmap_names: List[str], query_col: str) -> Optional[str]:
    """把使用者/LLM 給的欄名對應到實際表頭欄名（容錯：忽略大小寫/空白、雙向 contains）。"""
    if not query_col:
        return None
    q = _norm(query_col)
    for name in colmap_names:
        if _norm(name) == q:
            return name
    for name in colmap_names:
        if q in _norm(name) or _norm(name) in q:
            return name
    return None


def _to_number(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, AttributeError):
        return None


def _fmt_row(data: dict) -> str:
    """把一列資料格式化成可讀字串（不可含 {}，否則會破壞下游 ChatPromptTemplate）。"""
    return " ｜ ".join(f"{k}={v}" for k, v in data.items() if str(v).strip())


def _lookup_label(grid: Dict[int, Dict[int, str]], label: str) -> Optional[Dict]:
    """在整張表（含表頭上方的 metadata 區）找「標籤：值」的 metadata。
    例：標籤 'PjM' → 找到 E5='PjM:' → 回傳右側 F5 的值 'Eunice Hsiao'。
    用於 PjM、最後更新日期、Contingency Budget、Open/Closed 總數等頂部欄位。"""
    qn = _norm(label).rstrip(":：")
    if not qn:
        return None
    cands = []   # (rank, label_text_len, row, col, label_text)
    for row in grid:
        for col, val in grid[row].items():
            cn = _norm(val).rstrip(":：")
            if not cn:
                continue
            if cn == qn:
                rank = 0
            elif cn.startswith(qn) and len(cn) <= len(qn) + 3:
                rank = 1
            elif qn in cn:
                rank = 2
            else:
                continue
            cands.append((rank, len(cn), row, col, str(val).strip()))
    if not cands:
        return None
    cands.sort(key=lambda t: (t[0], t[1]))   # 優先精確、其次標籤最短（避免命中更長的相似標籤）
    _, _, row, col, label_text = cands[0]

    # 值 = 同列右側最近的非空格；若無，取正下方
    for c2 in sorted(grid[row]):
        if c2 > col and str(grid[row][c2]).strip():
            return {"label": label_text, "value": grid[row][c2],
                    "value_loc": f"{get_column_letter(c2)}{row}"}
    if (row + 1) in grid and col in grid[row + 1] and str(grid[row + 1][col]).strip():
        return {"label": label_text, "value": grid[row + 1][col],
                "value_loc": f"{get_column_letter(col)}{row + 1}"}
    return {"label": label_text, "value": None, "value_loc": None}


def _apply_filter(records, col_names, f):
    col = _match_column(col_names, f.get("column", ""))
    op = f.get("op", "eq")
    val = f.get("value", "")
    if col is None:
        return records, f"找不到欄位「{f.get('column')}」"
    out = []
    for rec in records:
        cell = rec["data"].get(col)
        if cell is None and op != "not_empty":
            continue
        cv = str(cell).strip() if cell is not None else ""
        keep = False
        if op == "eq":           keep = _norm(cv) == _norm(val)
        elif op == "ne":         keep = _norm(cv) != _norm(val)
        elif op == "contains":   keep = _norm(val) in _norm(cv)
        elif op == "not_contains": keep = _norm(val) not in _norm(cv)
        elif op == "not_empty":  keep = cv != ""
        elif op in ("gt", "lt", "gte", "lte"):
            a, b = _to_number(cv), _to_number(val)
            if a is not None and b is not None:
                keep = (a > b if op == "gt" else a < b if op == "lt"
                        else a >= b if op == "gte" else a <= b)
        if keep:
            out.append(rec)
    return out, None


# ── pandas auto-fallback（非標準表頭）────────────────────────────────
def _pandas_detect_header(df_raw) -> Optional[int]:
    """掃描前 20 列，挑分數最高的一列作為表頭（與 DB 路徑共用同一套
    `_detect_header_row` 評分邏輯，避免合併儲存格造成的「群組標題列」
    （如 "Sub-total"、"CTN: xxx"）這種稀疏列被當成第一個符合就採用的表頭，
    蓋掉下面真正逐欄欄名的那一列。"""

    def _is_num(v):
        try:
            float(str(v).replace(",", "").replace("%", ""))
            return True
        except (ValueError, TypeError):
            return False

    row_entries = []
    for i, row in df_raw.iterrows():
        cells = [{"value": str(v).strip(), "col": col} for col, v in enumerate(row)
                  if str(v).strip() not in ("", "nan", "None")]
        if len(cells) < 2:
            continue
        vals = [c["value"] for c in cells]
        non_num = sum(1 for v in vals if not _is_num(v))
        unique_r = len({v.lower() for v in vals}) / len(vals)
        if non_num / len(vals) >= 0.7 and unique_r >= 0.65:
            row_entries.append({"row_num": int(i), "cells": cells})

    header = _detect_header_row(row_entries)
    return header["row_num"] if header else None


def _pandas_query_fallback(file_path: str, sheet_name: Optional[str],
                           filters, aggregate, group_by, select) -> Optional[dict]:
    """當 DB 路徑的表頭偵測失敗時，用 pandas 重新偵測表頭並執行相同查詢。"""
    try:
        import pandas as pd

        raw = pd.read_excel(file_path, sheet_name=sheet_name,
                            header=None, nrows=20)
        hrow = _pandas_detect_header(raw)
        if hrow is None:
            return None

        df = pd.read_excel(file_path, sheet_name=sheet_name,
                           skiprows=hrow, header=0)
        df.columns = [str(c).strip() for c in df.columns]
        # 去掉全空列
        df = df.dropna(how="all")

        col_names = list(df.columns)

        # 套用 filters
        for f in (filters or []):
            col = _match_column(col_names, f.get("column", ""))
            if col is None:
                return None
            op, val = f.get("op", "eq"), str(f.get("value", ""))
            mask = df[col].astype(str).str.strip()
            if op == "eq":
                df = df[mask.str.lower() == val.lower()]
            elif op == "contains":
                df = df[mask.str.lower().str.contains(val.lower(), na=False)]
            elif op == "ne":
                df = df[mask.str.lower() != val.lower()]
            elif op == "not_empty":
                df = df[mask != ""]
            elif op in ("gt", "lt", "gte", "lte"):
                num_col = pd.to_numeric(df[col], errors="coerce")
                try:
                    b = float(val)
                    if op == "gt":   df = df[num_col > b]
                    elif op == "lt": df = df[num_col < b]
                    elif op == "gte": df = df[num_col >= b]
                    else:            df = df[num_col <= b]
                except ValueError:
                    return None

        # aggregate
        if aggregate:
            op = aggregate.get("op", "count")
            acol = aggregate.get("column")
            if op == "count":
                return {"status": "ok",
                        "content": f"符合條件的筆數：{len(df)}（pandas auto-detected header at row {hrow}）",
                        "data": {"pandas_fallback": True, "header_row": hrow}}
            mcol = _match_column(col_names, acol) if acol else None
            if mcol is None:
                return None
            nums = pd.to_numeric(df[mcol], errors="coerce").dropna()
            if nums.empty:
                return None
            if op == "max":
                idx = nums.idxmax()
                val = nums[idx]
                row_data = df.loc[idx].to_dict()
                return {"status": "ok",
                        "content": (f"{mcol} 的最大值為 {val:g}（列 {idx+hrow+2}）。"
                                    f"該列內容：{_fmt_row({k: str(v) for k, v in row_data.items()})}"),
                        "data": {"pandas_fallback": True}}
            if op == "min":
                idx = nums.idxmin()
                val = nums[idx]
                row_data = df.loc[idx].to_dict()
                return {"status": "ok",
                        "content": (f"{mcol} 的最小值為 {val:g}（列 {idx+hrow+2}）。"
                                    f"該列內容：{_fmt_row({k: str(v) for k, v in row_data.items()})}"),
                        "data": {"pandas_fallback": True}}
            result = nums.sum() if op == "sum" else nums.mean()
            return {"status": "ok",
                    "content": f"{mcol} 的{op} = {result:g}（共 {len(nums)} 筆）",
                    "data": {"pandas_fallback": True}}

        # group_by
        if group_by:
            gcol = _match_column(col_names, group_by)
            if gcol is None:
                return None
            counts = df[gcol].astype(str).str.strip().value_counts()
            counts = counts[counts.index != "nan"]
            content = f"依「{gcol}」分組計數：" + "、".join(
                f"{k}={v}" for k, v in counts.items())
            return {"status": "ok", "content": content,
                    "data": {"pandas_fallback": True, "header_row": hrow}}

        # 回傳篩選後的列
        sel_cols = [_match_column(col_names, s) for s in (select or [])]
        sel_cols = [c for c in sel_cols if c]
        shown = df[sel_cols] if sel_cols else df
        lines = [f"符合條件的列（共 {len(df)} 筆）："]
        for i, row in shown.head(50).iterrows():
            row_dict = {k: str(v) for k, v in row.items()
                        if str(v).strip() not in ("", "nan", "None")}
            lines.append(f"  R{i+hrow+2}: {_fmt_row(row_dict)}")
        return {"status": "ok", "content": "\n".join(lines),
                "data": {"pandas_fallback": True, "header_row": hrow}}

    except Exception:
        return None


# ── 主入口 ─────────────────────────────────────────────────────────
def query_excel_structured(file_path: str, sheet_name: Optional[str] = None,
                           filters: Optional[List[Dict]] = None,
                           aggregate: Optional[Dict] = None,
                           group_by: Optional[str] = None,
                           select: Optional[List[str]] = None,
                           lookup: Optional[object] = None) -> dict:
    if not file_path:
        return {"status": "error", "content": "未提供 file_path", "data": {}}

    try:
        conn = _connect()
        cur = conn.cursor(dictionary=True)
        fid = _resolve_file_id(cur, file_path)
        if fid is None:
            return {"status": "error",
                    "content": f"資料庫中找不到檔案：{file_path}（請先確認已匯入）",
                    "data": {"file_path": file_path}}

        used_sheet, grid, all_sheets = _load_sheet_grid(cur, fid, sheet_name)
        if not grid:
            return {"status": "error", "content": f"檔案無可查詢資料：{file_path}",
                    "data": {"sheets": all_sheets}}

        # lookup 模式：查頂部 metadata 的「標籤：值」（PjM、最後更新日期、Contingency Budget 等）。
        # 這些值在表頭之上，不在資料列中，故獨立於表格查詢處理。
        if lookup:
            labels = lookup if isinstance(lookup, list) else [lookup]
            found, lines = {}, []
            for lab in labels:
                res = _lookup_label(grid, str(lab))
                if res and res.get("value") not in (None, ""):
                    found[res["label"]] = res["value"]
                    lines.append(f"{res['label']}：{res['value']}（{res['value_loc']}）")
                else:
                    lines.append(f"{lab}：未在檔案中找到對應值")
            return {"status": "ok", "content": "；".join(lines),
                    "data": {"file_path": file_path, "sheet": used_sheet,
                             "lookup": labels, "found": found}}

        header_row_num, colmap = _detect_header(grid)
        if not colmap:
            fb = _pandas_query_fallback(file_path, used_sheet, filters, aggregate, group_by, select)
            if fb:
                return fb
            return {"status": "error",
                    "content": ("無法偵測表頭，無法做結構化查詢。"
                                "請先用 excel_preview 查看原始結構，"
                                "確認 skiprows/header 後再用 excel_pandas_query 查詢。"),
                    "data": {"sheet": used_sheet, "sheets": all_sheets}}

        col_names = list(colmap.values())
        records = _build_records(grid, header_row_num, colmap)

        # 排除「只有 1 格的模板空列」（如只填了 ID 的列），避免把模板列當資料筆數
        records = [r for r in records if r["nonempty"] >= 2]

        base_data = {
            "file_path": file_path, "sheet": used_sheet, "all_sheets": all_sheets,
            "header_row": header_row_num, "columns": col_names,
            "total_data_rows": len(records),
        }

        # 偵測欄名是否看起來像資料值（表頭偵測可能選錯列）。
        # 注意：不能用「含換行」當判斷依據——Excel 自動換行的多行表頭很常見
        # （如 "NUE\n(PCBA)"），含換行不代表選錯列，誤判會把正確結果丟掉改走較不準的 fallback。
        def _cols_look_like_data(names):
            suspicious = sum(
                1 for n in names
                if str(n).strip().lstrip("-0123456789.").strip() == ""   # 純數字
                or len(str(n)) > 40                                       # 過長
            )
            return suspicious >= 1

        _pandas_hint = (
            "（⚠️ 可用欄位看起來像資料值而非欄名，表頭偵測可能選錯列。"
            "建議先用 excel_preview 確認 skiprows/header，再用 excel_pandas_query 查詢）"
        )

        # 欄名看起來像資料值且有結構化查詢需求 → 直接先試 pandas fallback
        _needs_col = filters or aggregate or group_by or select
        if _cols_look_like_data(col_names) and _needs_col and not lookup:
            fb = _pandas_query_fallback(file_path, used_sheet,
                                        filters, aggregate, group_by, select)
            if fb:
                return fb

        # 套用篩選
        applied_filters = []
        for f in (filters or []):
            records, err = _apply_filter(records, col_names, f)
            if err:
                if _cols_look_like_data(col_names):
                    fb = _pandas_query_fallback(file_path, used_sheet,
                                                filters, aggregate, group_by, select)
                    if fb:
                        return fb
                    hint = _pandas_hint
                else:
                    hint = ""
                return {"status": "error",
                        "content": f"{err}。可用欄位：{col_names}{hint}",
                        "data": base_data}
            applied_filters.append(f)

        # group_by
        if group_by:
            gcol = _match_column(col_names, group_by)
            if gcol is None:
                return {"status": "error",
                        "content": f"找不到分組欄位「{group_by}」。可用欄位：{col_names}",
                        "data": base_data}
            counts = Counter(str(r["data"].get(gcol, "")).strip() for r in records
                             if str(r["data"].get(gcol, "")).strip())
            content = f"依「{gcol}」分組計數：" + "、".join(
                f"{k}={v}" for k, v in counts.most_common())
            return {"status": "ok", "content": content,
                    "data": {**base_data, "group_by": gcol, "groups": dict(counts),
                             "matched_rows": [r["row_num"] for r in records]}}

        # aggregate
        if aggregate:
            op = aggregate.get("op", "count")
            acol = aggregate.get("column")
            if op == "count":
                content = f"符合條件的筆數：{len(records)}"
                return {"status": "ok", "content": content,
                        "data": {**base_data, "aggregate": "count", "result": len(records),
                                 "matched_rows": [r["row_num"] for r in records]}}
            mcol = _match_column(col_names, acol)
            if mcol is None:
                return {"status": "error",
                        "content": f"找不到聚合欄位「{acol}」。可用欄位：{col_names}",
                        "data": base_data}
            nums = [(r, _to_number(r["data"].get(mcol))) for r in records]
            nums = [(r, n) for r, n in nums if n is not None]
            if not nums:
                return {"status": "ok", "content": f"欄位「{mcol}」沒有可計算的數值。",
                        "data": {**base_data, "aggregate": op, "column": mcol, "result": None}}
            if op in ("max", "min"):
                pick = (max if op == "max" else min)(nums, key=lambda t: t[1])
                rec, val = pick
                idcol = _match_column(col_names, "ID")
                idval = rec["data"].get(idcol) if idcol else None
                content = (f"{mcol} 的{'最大' if op=='max' else '最小'}值為 {val:g}"
                           f"（列 R{rec['row_num']}"
                           + (f"，ID={idval}" if idval else "") + "）。"
                           f"該列內容：{_fmt_row(rec['data'])}")
                return {"status": "ok", "content": content,
                        "data": {**base_data, "aggregate": op, "column": mcol,
                                 "result": val, "row_num": rec["row_num"], "row": rec["data"]}}
            vals = [n for _, n in nums]
            res = sum(vals) if op == "sum" else sum(vals) / len(vals)
            content = f"{mcol} 的{op} = {res:g}（共 {len(vals)} 筆數值）"
            return {"status": "ok", "content": content,
                    "data": {**base_data, "aggregate": op, "column": mcol, "result": res}}

        # 無 aggregate/group_by → 回傳符合篩選的列（select 指定欄位）
        sel_cols = [_match_column(col_names, s) for s in (select or [])]
        sel_cols = [c for c in sel_cols if c]
        lines = [f"符合條件的列（共 {len(records)} 筆）："]
        for r in records[:50]:
            if sel_cols:
                shown = {c: r["data"].get(c) for c in sel_cols}
            else:
                shown = r["data"]
            lines.append(f"  R{r['row_num']}: {_fmt_row(shown)}")
        return {"status": "ok", "content": "\n".join(lines),
                "data": {**base_data, "matched_rows": [r["row_num"] for r in records],
                         "rows": [{"row_num": r["row_num"], "data": r["data"]} for r in records[:50]]}}

    except Error as e:
        return {"status": "error", "content": f"查詢失敗：{e}", "data": {"file_path": file_path}}
    finally:
        try:
            cur.close(); conn.close()
        except Exception:
            pass


def describe_for_query(file_path: str, sheet_name: Optional[str] = None):
    """供 A2 路由節點使用：回傳 (all_sheets, used_sheet, columns)，
    讓 LLM 知道有哪些 sheet、主要 sheet 的欄名，才能正確產生 query_excel 參數。"""
    try:
        conn = _connect()
        cur = conn.cursor(dictionary=True)
        fid = _resolve_file_id(cur, file_path)
        if fid is None:
            return [], None, []
        used_sheet, grid, all_sheets = _load_sheet_grid(cur, fid, sheet_name)
        cols = []
        if grid:
            _, colmap = _detect_header(grid)
            cols = list(colmap.values())
        return all_sheets, used_sheet, cols
    except Error:
        return [], None, []
    finally:
        try:
            cur.close(); conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    P = ("/var/www/html/cctai.com/product/excel_bosch/Sharepoint/20260115_sharepoint/"
         "Hibiscus2 - Documents/01_Project_Management/Hibiscus 2_Risk Assessment.xlsx")
    print("— group by Risk Status —")
    print(query_excel_structured(P, group_by="Risk Status")["content"])
    print("\n— max Risk Index —")
    print(query_excel_structured(P, aggregate={"op": "max", "column": "Risk Index"})["content"])
    print("\n— filter Owner contains Rick, select ID/Category —")
    print(query_excel_structured(P, filters=[{"column": "Owner", "op": "contains", "value": "Rick"}],
                                 select=["ID", "Risk / Opportunity Category"])["content"])
    print("\n— filter Risk or Opportunity = Opportunity —")
    print(query_excel_structured(P, filters=[{"column": "Risk or Opportunity", "op": "eq", "value": "Opportunity"}],
                                 select=["ID"])["content"])
