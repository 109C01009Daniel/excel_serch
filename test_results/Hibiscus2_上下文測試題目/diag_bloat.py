"""臨時診斷：跑最少回合，dump 每條訊息的型別與長度，定位 12 萬字 bloat 來源。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from agent.lc_agent import run, reset_session, _graph
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage, SystemMessage

SID = "diag_bloat"
reset_session(SID)
for q in ["Hibiscus2 專案有沒有風險評估（Risk Assessment）相關的文件？",
          "第1個",
          "目前 Open 的風險或機會總共有幾筆？Closed 的有幾筆？"]:
    run(SID, q)
    print(f"\n=== 跑完：{q[:30]} ===")
    state = _graph.get_state({"configurable": {"thread_id": SID}})
    msgs = state.values.get("messages", [])
    total = 0
    for i, m in enumerate(msgs):
        c = m.content if isinstance(m.content, str) else str(m.content)
        total += len(c)
        kind = type(m).__name__
        tc = getattr(m, "tool_calls", None)
        extra = f" tool_calls={[t['name'] for t in tc]}" if tc else ""
        print(f"  [{i}] {kind} len={len(c)}{extra}  head={c[:70].replace(chr(10),' ')}")
    print(f"  >>> 訊息總字數: {total}")
    sys.stdout.flush()
