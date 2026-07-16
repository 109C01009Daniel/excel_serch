"""
pandas_tools — 補充工具，專門處理非標準表頭的 Excel 查詢
（表頭不在 R1、多層合併表頭等）

現有的 query_excel 使用啟發式表頭偵測；
這兩個工具改讓 LLM 自己看原始資料決定表頭位置，再用 pandas 執行查詢。
"""
import os
from typing import Optional
import pandas as pd
from langchain_core.tools import tool


@tool
def excel_preview(file_path: str, sheet_name: Optional[str] = None,
                  nrows: int = 12) -> str:
    """顯示 Excel 指定 Sheet 的前幾列原始資料，不做任何表頭偵測。
    用途：在呼叫 excel_pandas_query 之前，先看清楚表頭在第幾列、
    skiprows 要填幾。遇到 query_excel 無法正確偵測欄位時使用。

    Args:
        file_path: Excel 完整路徑
        sheet_name: Sheet 名稱（可選，不填則讀第一個 Sheet）
        nrows: 顯示幾列，預設 12
    """
    if not os.path.exists(file_path):
        return f"檔案不存在：{file_path}"
    try:
        xl = pd.ExcelFile(file_path)
        sheets = xl.sheet_names
        target = sheet_name if (sheet_name and sheet_name in sheets) else sheets[0]
        df = pd.read_excel(file_path, sheet_name=target, header=None, nrows=nrows)
        lines = [
            f"【檔案】{os.path.basename(file_path)}",
            f"【Sheet】{target}（共 {len(sheets)} 個 Sheet：{sheets}）",
            f"【前 {nrows} 列原始資料（row 0-based）】",
            df.to_string(na_rep=""),
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"讀取失敗：{e}"


@tool
def excel_pandas_query(file_path: str, sheet_name: Optional[str] = None,
                       skiprows: int = 0, header: int = 0,
                       multi_header: Optional[str] = None,
                       code: str = "") -> str:
    """用 pandas 對 Excel 做精確查詢。適用於 query_excel 無法正確偵測欄位的情況
    （例如表頭不在第一列、或多層合併表頭）。
    建議先用 excel_preview 確認 skiprows / header 的值再呼叫。

    Args:
        file_path: Excel 完整路徑
        sheet_name: Sheet 名稱（可選）
        skiprows: 跳過前幾列（表頭之前的 metadata 列數，0-based，預設 0）
        header: 表頭在第幾列，skiprows 之後 0-based 算起（預設 0 = 第一列）
        multi_header: 多層表頭時填 "0,1" 之類的字串（對應 pd.read_excel header=[0,1]）
        code: pandas 查詢程式碼。
              可用變數：df（已載入的 DataFrame）、pd。
              把最終結果賦值給 result 變數。
              範例：
                result = df[df['Type'] == 'EE'].shape[0]
                result = df[df['#'] == 3][['Issue', 'Sub-Type']].to_string()
                result = df.groupby('Type').size().to_string()
    """
    if not os.path.exists(file_path):
        return f"檔案不存在：{file_path}"
    if not code.strip():
        return "請提供 code 參數（pandas 查詢程式碼）"
    try:
        hdr = [int(x) for x in multi_header.split(",")] if multi_header else header
        df = pd.read_excel(
            file_path,
            sheet_name=sheet_name,
            skiprows=skiprows,
            header=hdr,
        )
        # 多層表頭時把欄名 tuple 壓成 "A / B" 字串，方便 code 引用
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [" / ".join(str(c).strip() for c in col if str(c) != "nan")
                          for col in df.columns]

        safe_builtins = {k: __builtins__[k] for k in ("len", "str", "int", "float",
                                                        "list", "dict", "range", "print")
                         if k in __builtins__} if isinstance(__builtins__, dict) else {}
        local = {"df": df, "pd": pd, "result": None}
        exec(code, {"__builtins__": safe_builtins}, local)

        result = local.get("result")
        if result is None:
            # code 沒設 result → 回傳欄名 + 前 5 列供 debug
            return (f"[未設定 result] 欄位：{list(df.columns)}\n"
                    f"前 5 列：\n{df.head().to_string(na_rep='')}")
        if hasattr(result, "to_string"):
            return result.to_string(na_rep="")
        return str(result)

    except Exception as e:
        return (f"執行失敗：{e}\n"
                f"提示：請先用 excel_preview 確認表頭位置，再調整 skiprows/header 參數")


PANDAS_TOOLS = [excel_preview, excel_pandas_query]
