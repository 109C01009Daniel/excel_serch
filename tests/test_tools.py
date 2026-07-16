"""
Layer 1 測試：直接測工具層，不需要 LLM，< 10 秒完成
執行：python tests/test_tools.py
"""
import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tools.lc_tools import search_filename, search_content, read_file, read_excel_full, list_files

GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
RESET  = "\033[0m"
BOLD   = "\033[1m"

results = {"pass": 0, "fail": 0, "errors": []}

def run_tool(tool_name: str, args: dict) -> str:
    tool_map = {
        "search_filename": search_filename,
        "search_content":  search_content,
        "read_file":       read_file,
        "read_excel_full":  read_excel_full,
        "list_files":      list_files,
    }
    fn = tool_map[tool_name]
    return fn.invoke(args)

def check(name: str, output: str, case: dict):
    passed = True
    fail_reasons = []

    # 計算結果數量（從輸出解析）
    result_count = output.count("路徑：")

    min_r = case.get("expect_min_results")
    max_r = case.get("expect_max_results")

    if min_r is not None and result_count < min_r:
        passed = False
        fail_reasons.append(f"結果數 {result_count} < 預期最少 {min_r}")

    if max_r is not None and result_count > max_r:
        passed = False
        fail_reasons.append(f"結果數 {result_count} > 預期最多 {max_r}")

    for kw in case.get("expect_in_output", []):
        if kw.lower() not in output.lower():
            passed = False
            fail_reasons.append(f"輸出未包含「{kw}」")

    for kw in case.get("expect_not_in_output", []):
        if kw.lower() in output.lower():
            passed = False
            fail_reasons.append(f"輸出不應包含「{kw}」但包含了")

    if passed:
        print(f"  {GREEN}✅ PASS{RESET}  {name}")
        results["pass"] += 1
    else:
        print(f"  {RED}❌ FAIL{RESET}  {name}")
        for r in fail_reasons:
            print(f"         → {r}")
        print(f"         輸出前段：{output[:120].replace(chr(10),' ')}")
        results["fail"] += 1
        results["errors"].append({"name": name, "reasons": fail_reasons})


def main():
    with open(os.path.join(os.path.dirname(__file__), "test_cases.json")) as f:
        cases = json.load(f)["tool_tests"]

    print(f"\n{BOLD}=== Layer 1：工具層測試（共 {len(cases)} 個）==={RESET}\n")
    t0 = time.time()

    for case in cases:
        try:
            output = run_tool(case["tool"], case["args"])
            check(case["name"], output, case)
        except Exception as e:
            print(f"  {RED}❌ ERROR{RESET}  {case['name']}: {e}")
            results["fail"] += 1
            results["errors"].append({"name": case["name"], "reasons": [str(e)]})

    elapsed = time.time() - t0
    total = results["pass"] + results["fail"]
    print(f"\n{BOLD}結果：{results['pass']}/{total} 通過  耗時 {elapsed:.1f}s{RESET}")

    if results["fail"] > 0:
        sys.exit(1)

if __name__ == "__main__":
    main()
