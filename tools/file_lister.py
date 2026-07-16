"""
工具：列出資料夾內的 Excel 檔案
當用戶問「有哪些文件」、「某專案下有什麼」時使用
"""
import os
import re
from typing import List, Dict, Optional
from config import SHAREPOINT_DIR


def list_files(project: str = None, folder_hint: str = None, limit: int = 20) -> Dict:
    """
    列出 Sharepoint 下的 Excel 檔案清單

    輸入：
        project:     專案名稱，例如 "Larnaca"（可選）
        folder_hint: 子資料夾提示，例如 "Risk" / "Engineering"（可選）
        limit:       最多回傳幾個檔案

    輸出：
        {
            "total": 15,
            "projects": ["Deneb", "Hibiscus2", "Larnaca"],
            "files": [
                {
                    "file_name": "...",
                    "file_path": "...",
                    "project": "Larnaca",
                    "folder": "13_Project_Risk_assessment"
                },
                ...
            ]
        }
    """
    if not os.path.exists(SHAREPOINT_DIR):
        return {"total": 0, "projects": [], "files": []}

    all_files = []
    projects_found = set()

    for root, dirs, files in os.walk(SHAREPOINT_DIR):
        rel = os.path.relpath(root, SHAREPOINT_DIR)
        parts = rel.split(os.sep)

        # 過濾專案
        if project:
            if not any(project.lower() in p.lower() for p in parts):
                continue

        # 過濾子資料夾
        if folder_hint:
            if not any(folder_hint.lower() in p.lower() for p in parts):
                continue

        for fname in files:
            if not _is_excel(fname):
                continue
            if fname.startswith('~$'):
                continue

            file_path = os.path.join(root, fname)
            project_name = _extract_project(parts)
            folder_name = os.path.basename(root)

            projects_found.add(project_name)
            all_files.append({
                "file_name": fname,
                "file_path": file_path,
                "project": project_name,
                "folder": folder_name
            })

    return {
        "total": len(all_files),
        "projects": sorted(projects_found),
        "files": all_files[:limit]
    }


def list_projects() -> List[str]:
    """列出所有可用的專案名稱"""
    projects = set()
    if not os.path.exists(SHAREPOINT_DIR):
        return []

    for entry in os.scandir(SHAREPOINT_DIR):
        if entry.is_dir():
            for sub in os.scandir(entry.path):
                if sub.is_dir():
                    match = re.match(r'^(.+?)\s*-\s*Documents', sub.name)
                    if match:
                        projects.add(match.group(1).strip())
                    else:
                        projects.add(sub.name)
    return sorted(projects)


def _is_excel(fname: str) -> bool:
    return fname.lower().endswith(('.xlsx', '.xlsm', '.xls'))


def _extract_project(parts: List[str]) -> str:
    for part in parts:
        match = re.match(r'^(.+?)\s*-\s*Documents', part)
        if match:
            return match.group(1).strip()
    return parts[1] if len(parts) > 1 else "Unknown"


if __name__ == "__main__":
    print("可用專案：", list_projects())
    result = list_files(project="Larnaca", folder_hint="Risk")
    print(f"\nLarnaca Risk 相關檔案（共 {result['total']} 個）：")
    for f in result['files']:
        print(f"  {f['folder']} / {f['file_name']}")
