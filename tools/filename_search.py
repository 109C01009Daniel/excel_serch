"""
工具：搜尋檔案名稱
當用戶指定文件類型、文件名稱時使用
例如：「找 Risk Management 文件」、「Larnaca 的 thermal test 報告」
"""
import os
import re
from typing import List, Dict
from config import SHAREPOINT_DIR


def search_filename(query: str, project: str = None, limit: int = 10) -> List[Dict]:
    """
    在 Sharepoint 資料夾中搜尋檔案名稱

    輸入：
        query:   要搜尋的檔名關鍵字，例如 "Risk Management"
        project: 限定專案範圍，例如 "Larnaca"（可選）
        limit:   最多回傳幾個

    輸出：
        [
            {
                "file_name": "Larnaca_Risk_Management_20210528xlsm.xlsm",
                "file_path": "/path/to/file.xlsm",
                "project": "Larnaca",
                "folder": "13_Project_Risk_assessment",
                "relevance": 3   # 命中分數，越高越相關
            },
            ...
        ]
    """
    if not query:
        return []

    results = []
    query_terms = [t.strip().lower() for t in re.split(r'[\s_\-]+', query) if t.strip()]

    search_root = SHAREPOINT_DIR
    if not os.path.exists(search_root):
        print(f"[filename_search] 資料夾不存在：{search_root}")
        return []

    for root, dirs, files in os.walk(search_root):
        # 如果指定了專案，只搜該專案資料夾
        if project:
            rel = os.path.relpath(root, search_root)
            if not any(project.lower() in part.lower() for part in rel.split(os.sep)):
                continue

        for fname in files:
            if not _is_excel(fname):
                continue
            if fname.startswith('~$'):
                continue

            fname_lower = fname.lower()
            score = _score(fname_lower, query_terms)
            if score == 0:
                continue

            file_path = os.path.join(root, fname)
            project_name = _extract_project(root, search_root)
            folder_name = os.path.basename(root)

            results.append({
                "file_name": fname,
                "file_path": file_path,
                "project": project_name,
                "folder": folder_name,
                "relevance": score
            })

    # 依相關性降序排列
    results.sort(key=lambda x: x["relevance"], reverse=True)
    return results[:limit]


def _score(fname_lower: str, query_terms: List[str]) -> int:
    """計算檔名與查詢的相關性分數"""
    if not query_terms:
        return 0

    matched = sum(1 for t in query_terms if t in fname_lower)
    if matched == 0:
        return 0

    # 所有詞都命中，分數加成
    if matched == len(query_terms):
        return matched * 2
    return matched


def _is_excel(fname: str) -> bool:
    return fname.lower().endswith(('.xlsx', '.xlsm', '.xls'))


def _extract_project(folder_path: str, root: str) -> str:
    """從路徑中提取專案名稱"""
    rel = os.path.relpath(folder_path, root)
    parts = rel.split(os.sep)
    if len(parts) >= 2:
        # 第二層通常是 "Deneb - Documents"
        match = re.match(r'^(.+?)\s*-\s*Documents', parts[1])
        if match:
            return match.group(1).strip()
        return parts[1]
    elif parts:
        match = re.match(r'^(.+?)\s*-\s*Documents', parts[0])
        if match:
            return match.group(1).strip()
    return "Unknown"


if __name__ == "__main__":
    import sys
    query = sys.argv[1] if len(sys.argv) > 1 else "Risk Management"
    project = sys.argv[2] if len(sys.argv) > 2 else None
    results = search_filename(query, project)
    print(f"搜尋「{query}」{f'（專案：{project}）' if project else ''}，找到 {len(results)} 個：")
    for r in results:
        print(f"  [{r['relevance']}分] {r['project']} / {r['file_name']}")
        print(f"         {r['file_path']}")
