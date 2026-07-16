"""
工具1：SQL 搜尋候選檔案
用關鍵字查 MariaDB，回傳最相關的候選檔案路徑清單
"""
import math
import mysql.connector
from mysql.connector import Error
from typing import List, Dict
from config import DB_CONFIG, CANDIDATE_FILE_LIMIT

# 初始撈取的候選數倍率：先撈 limit × N 筆，再用飽和密度分數重排後取前 limit 筆
_OVERSAMPLE = 4


def search_candidate_files(keywords: List[str], limit: int = CANDIDATE_FILE_LIMIT,
                            project_hint: str = None) -> List[Dict]:
    """
    用關鍵字搜尋 MariaDB，回傳候選檔案清單

    排序邏輯（飽和密度分數）：
      每個關鍵字的命中數先封頂（cap=5），再除以檔案總 cell 數取密度，
      所有關鍵字密度加總取平均 → 最終分數。
      這讓「小檔案中少量精確命中」的排名高於「大型報表中大量噪音命中」。

    輸入：
        keywords:     關鍵字清單，例如 ["R&D Head"] 或 ["Closed", "Risk"]
        limit:        最多回傳幾個候選檔案
        project_hint: 限定專案路徑關鍵字，例如 "Hibiscus2"（可選）
    """
    if not keywords:
        return []

    valid_keywords = [k.strip() for k in keywords if k.strip() and len(k.strip()) >= 2]
    if not valid_keywords:
        return []

    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor(dictionary=True)

        # ── Step 1：OR 條件撈出候選池（撈 OVERSAMPLE 倍，確保正確檔案在池中）──
        or_conditions = " OR ".join(["c.value_lower LIKE %s" for _ in valid_keywords])
        params = [f'%{k.lower()}%' for k in valid_keywords]

        project_condition = ""
        if project_hint:
            project_condition = " AND f.file_path LIKE %s"
            params.append(f'%{project_hint}%')

        oversample_limit = limit * _OVERSAMPLE
        sql = f"""
            SELECT
                f.file_id,
                f.file_name,
                f.file_path,
                f.cell_count,
                COUNT(*) AS match_count
            FROM cells c
            JOIN files f ON c.file_id = f.file_id
            WHERE ({or_conditions}){project_condition}
            GROUP BY f.file_id, f.file_name, f.file_path, f.cell_count
            ORDER BY COUNT(*) / GREATEST(f.cell_count + 100, 100) DESC,
                     COUNT(*) DESC
            LIMIT %s
        """
        params.append(oversample_limit)
        cursor.execute(sql, params)
        rows = cursor.fetchall()

        if not rows:
            return []

        # ── Step 2：對候選池計算每個關鍵字的個別命中數（批次查詢，一次一關鍵字）──
        file_ids = [row['file_id'] for row in rows]
        placeholders = ','.join(['%s'] * len(file_ids))

        # kw_counts[file_id][keyword] = 命中 cell 數
        kw_counts: Dict[int, Dict[str, int]] = {row['file_id']: {} for row in rows}

        for kw in valid_keywords:
            cursor.execute(
                f"SELECT file_id, COUNT(*) AS cnt "
                f"FROM cells "
                f"WHERE value_lower LIKE %s AND file_id IN ({placeholders}) "
                f"GROUP BY file_id",
                [f'%{kw.lower()}%'] + file_ids
            )
            for r in cursor.fetchall():
                kw_counts[r['file_id']][kw] = r['cnt']

        # ── Step 3：計算飽和密度分數並重新排序 ──
        # 飽和上限 = sqrt(cell_count)，隨檔案大小動態調整：
        #   - 小檔案（191 cells）：cap ≈ 14，3 次命中直接用，密度 = 3/191 = 1.57%
        #   - 大財務報表（410864 cells）：cap ≈ 641，24020 次命中被壓到 641/410864 = 0.16%
        #   - 中型 Risk Management（735 cells）：cap ≈ 27，32 次命中取 27/735 = 3.69%
        for row in rows:
            fid      = row['file_id']
            cell_cnt = max(row.get('cell_count') or 1, 1)
            cap      = math.sqrt(cell_cnt)
            score    = 0.0
            for kw in valid_keywords:
                raw       = kw_counts.get(fid, {}).get(kw, 0)
                saturated = min(raw, cap)
                score    += saturated / cell_cnt
            coverage = sum(1 for kw in valid_keywords if kw_counts.get(fid, {}).get(kw, 0) > 0)
            row['_relevance_score'] = coverage * 1000 + score / max(len(valid_keywords), 1) * 1000

        rows.sort(key=lambda r: r['_relevance_score'], reverse=True)
        rows = rows[:limit]

        # ── Step 4：補充命中關鍵字清單 + 精確位置（只對最終 top-N 做）──
        results = []
        for row in rows:
            matched = _find_matched_keywords(cursor, row['file_id'], valid_keywords)
            hits    = _get_hit_locations(cursor, row['file_id'], valid_keywords)
            results.append({
                "file_id":          row['file_id'],
                "file_name":        row['file_name'],
                "file_path":        row['file_path'],
                "match_count":      row['match_count'],
                "matched_keywords": matched,
                "hits":             hits,
            })

        return results

    except Error as e:
        print(f"[sql_search] 資料庫錯誤: {e}")
        return []
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals():
            conn.close()


def _find_matched_keywords(cursor, file_id: int, keywords: List[str]) -> List[str]:
    """查出這個檔案實際命中了哪些關鍵字"""
    matched = []
    for kw in keywords:
        cursor.execute(
            "SELECT 1 FROM cells WHERE file_id = %s AND value_lower LIKE %s LIMIT 1",
            (file_id, f'%{kw.lower()}%')
        )
        if cursor.fetchone():
            matched.append(kw)
    return matched


def _get_hit_locations(cursor, file_id: int, keywords: List[str], limit: int = 30) -> List[Dict]:
    """
    取得命中的精確位置（sheet_name + row_num）
    這樣第二層讀檔時可以定點讀取，不用從頭掃
    """
    if not keywords:
        return []

    or_conditions = " OR ".join(["value_lower LIKE %s" for _ in keywords])
    params = [f'%{kw.lower()}%' for kw in keywords] + [file_id, limit]

    cursor.execute(f"""
        SELECT sheet_name, row_num, cell_location, value
        FROM cells
        WHERE ({or_conditions}) AND file_id = %s
        ORDER BY sheet_name, row_num
        LIMIT %s
    """, params)

    return [
        {
            "sheet_name": r["sheet_name"],
            "row_num": r["row_num"],
            "cell_location": r["cell_location"],
            "value": r["value"]
        }
        for r in cursor.fetchall()
    ]


def get_hit_locations_for_file(file_path: str, keywords: List[str],
                               limit: int = 100) -> List[Dict]:
    """
    針對已知 file_path 取得命中的精確位置。

    read_file 已經拿到使用者或 search tool 選定的檔案時，應使用這個 exact
    file_path 查詢，而不是重新做候選檔案搜尋。這可以避免跨專案同關鍵字
    命中太多時，正確檔案被候選池擠掉。
    """
    valid_keywords = [k.strip() for k in keywords if k and k.strip()]
    if not file_path or not valid_keywords:
        return []

    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor(dictionary=True)

        or_conditions = " OR ".join(["c.value_lower LIKE %s" for _ in valid_keywords])
        params = [f'%{kw.lower()}%' for kw in valid_keywords] + [file_path, limit]

        cursor.execute(f"""
            SELECT c.sheet_name, c.row_num, c.cell_location, c.value
            FROM cells c
            JOIN files f ON c.file_id = f.file_id
            WHERE ({or_conditions}) AND f.file_path = %s
            ORDER BY c.sheet_name, c.row_num
            LIMIT %s
        """, params)

        return [
            {
                "sheet_name": r["sheet_name"],
                "row_num": r["row_num"],
                "cell_location": r["cell_location"],
                "value": r["value"]
            }
            for r in cursor.fetchall()
        ]

    except Error as e:
        print(f"[sql_search] 指定檔案 hits 查詢錯誤: {e}")
        return []
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals():
            conn.close()


if __name__ == "__main__":
    # 快速測試
    results = search_candidate_files(["Deneb", "cost"])
    print(f"找到 {len(results)} 個候選檔案：")
    for r in results:
        print(f"  [{r['match_count']} 筆] {r['file_name']}")
        print(f"    命中關鍵字：{r['matched_keywords']}")
        print(f"    路徑：{r['file_path']}")
