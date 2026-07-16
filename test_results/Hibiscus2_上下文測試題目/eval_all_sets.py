"""
通用評估 runner — 一次跑多套題庫，量整體準確率（廣度測試）。

設計與 eval_01 一致：
  - 每套題各自一個 session（套內連續、套間 reset）
  - Q1 後插入「第1個」鎖定檔案回合（不計分）
  - 三維判分：檢索正確 / 答案正確（關鍵字）/ 工具序列
  - 列舉、彙整、摘要、跨 Sheet 等關鍵字比對不可靠者 → scoring="manual"

注意：02/04/05 的標準答案尚未逐格核對 Excel，判分以 .md 為準，可疑值需人工複驗。
"""
import sys, os, json, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from agent.lc_agent import run, reset_session

BASE = ("/var/www/html/cctai.com/product/excel_bosch/Sharepoint/20260115_sharepoint/"
        "Hibiscus2 - Documents/")

# 每套：name, target（檔名關鍵字）, cases
SETS = [
    {
        "name": "02_OPL", "target": "Hibiscus 2_OPL.xlsx",
        "cases": [
            ("Q1", "Hibiscus2 的 OPL（Open Point List）檔案在哪裡？裡面大概有哪些 Sheet？", "retrieval_only", [], []),
            ("SEL", "第1個", "setup", [], []),
            ("Q2", "Team List 裡，R&D Sponsor 是誰？他在哪個地點？", "auto", ["Sun Marty"], ["Taipei"]),
            ("Q3", "Core Project Team（CPT）裡的 PM（Product Manager）是誰？", "auto", [], ["Bart", "Eindhoven", "Derkx"]),
            ("Q4", "OPL_Camera 這個 Sheet 裡，目前狀態是 Open 的項目有幾項？分別是什麼主題？", "manual", [], ["open"]),
            ("Q5", "「Lens selection」這個項目的負責人是誰？目前狀態是什麼？", "auto", ["Closed"], ["Bart", "Eunice"]),
            ("Q6", "剛剛提到的 Lens selection，最後決定用哪一款 Lens？", "auto", [], ["Evetar", "E3746"]),
            ("Q7", "我想看一下這份 OPL 檔案的整體重點摘要。", "manual", [], []),
            ("Q8", "摘要裡提到負責最多項目的人是誰？", "manual", [], []),
            ("Q9", "它裡面有沒有跟 Cost 或 Budget 相關的 Sheet？內容大概是什麼？", "manual", [], ["Cost", "PPC", "Tooling"]),
            ("Q10", "回到一開始問的 Team List，Business Sponsor 是誰？", "auto", [], ["Dmitry", "Rybakov"]),
        ],
    },
    {
        "name": "03_Key_Part_List", "target": "key_part_list",
        "cases": [
            ("Q1", "Hibiscus2 專案有沒有關鍵零件清單（Key Part List / BOM）的文件？", "retrieval_only", [], []),
            ("SEL", "第1個", "setup", [], []),
            ("Q2", "這份檔案裡總共列出幾項關鍵零件？", "auto", ["15"], []),
            ("Q3", "Sensor 這項用的是哪個品牌、哪個型號？", "auto", ["IMX676"], ["OV"]),
            ("Q4", "Lens 的型號目前是已經確定還是 TBD？", "auto", ["TBD"], []),
            ("Q5", "哪些項目的 Brand 是 TI（Texas Instruments）？列出來。", "manual", [], ["DRV8830", "LP5009", "DP83867", "TPS92200"]),
            ("Q6", "剛剛列出的這些 TI 零件裡，有哪幾個的 Note 標示為 \"Recommend\" 而不是 \"Specify\"？", "manual", [], ["TPS92200", "IR LED"]),
            ("Q7", "這份檔案的整體摘要是什麼？（用途、內容、重點）", "manual", [], []),
            ("Q8", "摘要中提到的 Gyro sensor，是哪個品牌、型號？", "auto", ["BMI270"], ["Bosch"]),
            ("Q9", "這份檔案是哪一天更新的？", "auto", [], ["2025-10-08", "20251008", "10-08"]),
            ("Q10", "跟剛剛的 Sensor 相比，EEPROM 用的是哪個品牌？", "auto", [], ["M24128", "ST"]),
        ],
    },
    {
        "name": "04_Lessons_Learned", "target": "Lessons learn for Hibiscus 2",
        "cases": [
            ("Q1", "Hibiscus2 有沒有「經驗教訓」（Lessons Learned）相關的文件？", "retrieval_only", [], []),
            ("SEL", "第1個", "setup", [], []),
            ("Q2", "這份檔案裡，Type 是 EE 的項目有幾筆？", "auto", ["3"], ["HDMI", "PCBA", "DDR"]),
            ("Q3", "第3筆（# = 3）的 Issue 是什麼？對應的 Sub-Type 是什麼？", "auto", [], ["CMF", "logo", "colour", "顏色"]),
            ("Q4", "關於 HDMI Certificate 這個議題，root cause 跟建議的 Solution 分別是什麼？", "auto", [], ["CRS"]),
            ("Q5", "針對這個 HDMI 議題，在 Hibiscus 2 專案裡實際採取了什麼 Actions？", "manual", [], ["RFQ", "budget"]),
            ("Q6", "Sub-Type 為 \"DDR\" 的項目有幾筆？分別是什麼問題？", "auto", ["2"], ["Reboot", "Shmoo"]),
            ("Q7", "我想知道這份檔案整體的重點摘要。", "manual", [], []),
            ("Q8", "摘要中提到 Type 為 \"ME\" 的項目最多，它們大致是什麼類型的問題？", "manual", [], []),
            ("Q9", "這份檔案除了「Hibiscus 2」這個 Sheet 之外，還有其他 Sheet 嗎？裡面記錄的是什麼？", "auto", [], ["Raw data", "Sheet1"]),
            ("Q10", "\"Raw data\" 裡第2筆（Microphone）的 Actions in Nicosia，跟剛剛 Hibiscus 2 Sheet 裡同一筆的 Actions 有什麼不同？", "manual", [], ["Nicosia", "RFQ"]),
        ],
    },
    {
        "name": "05_Sample_Allocation", "target": "Sample alloaction",
        "cases": [
            ("Q1", "Hibiscus2 有沒有樣品分配（Sample Allocation）相關的文件？", "retrieval_only", [], []),
            ("SEL", "第1個", "setup", [], []),
            ("Q2", "這份檔案的 Summary 裡，列出了哪幾種 sample 類型（A / C1 / C2 / D）？", "manual", [], ["sample", "C1", "C2"]),
            ("Q3", "CTN #1（NDS-5804-F360）的 Description 是什麼？", "auto", [], ["Fixed dome", "360"]),
            ("Q4", "在 Sample Allocation 裡，CTN A（NDS-5804-F360）這組樣品，負責 NUE (PCBA) 測試的人是誰？", "auto", [], ["Sting", "Andreas"]),
            ("Q5", "剛剛提到的這個人，他是不是也負責其他 CTN（例如 #2 NDS-5804-F360LE）的 NUE 測試？", "manual", [], ["Sting", "Andreas"]),
            ("Q6", "ShippingAddresses 裡，Taipei 的聯絡人是誰？", "auto", [], ["Arial", "Edward"]),
            ("Q7", "我想要這份檔案的整體摘要，主要在講什麼？", "manual", [], []),
            ("Q8", "摘要裡提到的 ShippingAddresses，剛剛問的 Taipei 聯絡人完整地址是什麼？", "manual", [], ["Taipei", "Jianguo", "7734"]),
            ("Q9", "這份檔案裡的 CTN 這個 Sheet，跟 Sample Allocation 裡用的 CTN 編號是同一套嗎？大概記錄什麼內容？", "manual", [], []),
            ("Q10", "整體來說，Hibiscus2 目前規劃的 A sample 跟 D sample 數量，哪一個比較多？", "manual", [], []),
        ],
    },
]

SEARCH = "search_filename"


def _norm(s): return re.sub(r"\s+", "", (s or "").lower())


def judge_answer(content, scoring, all_kw, any_kw):
    if scoring in ("retrieval_only", "setup"):
        return None
    c = _norm(content)
    missing = [k for k in all_kw if _norm(k) not in c]
    hit_any = [k for k in any_kw if _norm(k) in c]
    return (not missing) and ((not any_kw) or bool(hit_any))


def check_retrieval(result, target):
    blob = _norm(json.dumps(result.get("sources", []), ensure_ascii=False))
    blob += _norm(json.dumps(result.get("tool_calls", []), ensure_ascii=False))
    blob += _norm(result.get("content", ""))
    if _norm(target) in blob:
        return True
    actions = [t.get("action") for t in result.get("tool_calls", [])]
    used = any(a in ("read_file", "read_excel_full", "query_excel") for a in actions)
    return used and not any(a == SEARCH for a in actions)


def run_set(spec):
    sid = f"eval_{spec['name']}"
    reset_session(sid)
    rows = []
    for qid, q, scoring, all_kw, any_kw in spec["cases"]:
        result = run(sid, q)
        content = result.get("content", "")
        actions = [t.get("action") for t in result.get("tool_calls", [])]
        ans = judge_answer(content, scoring, all_kw, any_kw)
        ret = check_retrieval(result, spec["target"])
        rows.append({"id": qid, "scoring": scoring, "ans": ans, "ret": ret,
                     "actions": actions, "content": content})
        mark = {True: "✅", False: "❌", None: "—"}[ans]
        print(f"  [{spec['name']}] {qid} ans={mark} ret={'✅' if ret else '❌'} "
              f"tools={actions}")
        print(f"      A: {content[:150].replace(chr(10),' ')}")
        sys.stdout.flush()
    return rows


def summarize(name, rows):
    scored = [r for r in rows if r["scoring"] != "setup"]
    auto = [r for r in scored if r["scoring"] == "auto"]
    manual = [r for r in scored if r["scoring"] == "manual"]
    auto_ok = sum(1 for r in auto if r["ans"])
    ret_ok = sum(1 for r in scored if r["ret"])
    qe = sum(1 for r in scored if "query_excel" in r["actions"])
    print(f"\n--- {name} ---")
    print(f"  自動判分答對：{auto_ok}/{len(auto)}" + (f" = {100*auto_ok/len(auto):.0f}%" if auto else ""))
    print(f"  檢索正確：{ret_ok}/{len(scored)}")
    print(f"  使用 query_excel 的題數：{qe}")
    print(f"  人工複核題：{[r['id'] for r in manual]}")
    return {"name": name, "auto_ok": auto_ok, "auto_total": len(auto),
            "ret_ok": ret_ok, "scored": len(scored), "qe": qe}


def main():
    overall = []
    for spec in SETS:
        print(f"\n{'='*72}\n跑題庫：{spec['name']}\n{'='*72}")
        rows = run_set(spec)
        overall.append(summarize(spec["name"], rows))

    print(f"\n\n{'#'*72}\n# 廣度總表（4 套）\n{'#'*72}")
    ta = sum(o["auto_ok"] for o in overall); tt = sum(o["auto_total"] for o in overall)
    tr = sum(o["ret_ok"] for o in overall); ts = sum(o["scored"] for o in overall)
    tq = sum(o["qe"] for o in overall)
    for o in overall:
        print(f"  {o['name']:24} 自動答對 {o['auto_ok']}/{o['auto_total']}  "
              f"檢索 {o['ret_ok']}/{o['scored']}  query_excel {o['qe']} 次")
    print(f"\n  合計：自動答對 {ta}/{tt}"
          + (f" = {100*ta/tt:.0f}%" if tt else "")
          + f"；檢索 {tr}/{ts}；query_excel 共用 {tq} 次")


if __name__ == "__main__":
    main()
