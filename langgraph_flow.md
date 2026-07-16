# LangGraph Agent 流程圖

由 `get_graph_definition()` 的 `g.draw_mermaid()` 自動產生（`agent/lc_agent.py:1169`）。
實線 `-->` = 固定邊（`add_edge`）；虛線 `-.->` = 條件邊（`add_conditional_edges`，需先跑 `route_*` 函式）。

```mermaid
graph TD;
	__start__([__start__]):::first
	compress(compress)
	clarify(clarify)
	resolve_context(resolve_context)
	think(think)
	execute(execute)
	reflect(reflect)
	answer(answer)
	followup(followup)
	auto_read(auto_read)
	__end__([__end__]):::last
	__start__ --> compress;
	compress --> clarify;
	clarify -. "end" .-> __end__;
	clarify -.-> resolve_context;
	resolve_context -.-> execute;
	resolve_context -.-> think;
	think -.-> execute;
	think -.-> answer;
	execute --> reflect;
	reflect -.-> think;
	reflect -.-> answer;
	reflect -.-> auto_read;
	reflect -.-> followup;
	auto_read -.-> think;
	auto_read -.-> answer;
	answer --> __end__;
	followup --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
