---
id: 0038-for-the-stock-agents-project-integration
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-16T14:23:00
completed: 2026-06-17T14:55:00
order: 38
---
For the stock-agents project: [Integration] Pluggable MCP tool sources + a machine-readable report export — The pipeline hardwires the DuckDuckGo MCP server in `graph.py`. Add an `MCP_SERVERS` config (a JSON/env list of stdio MCP commands) so the researcher can additionally pull from, e.g., a filesystem or finance MCP server without code edits, and have the writer also emit a structured `report.json` (ticker, profitability timeline, buy-window recommendation) so the report is consumable by other apps.

## History
000047 2026-06-16 14:23 [limit-requeued] For the stock-agents project: [Integration] Pluggable MCP tool sources + a machine-readable report export — The pipeline hardwires the DuckDuckGo MCP server in `graph.py`. Add an `MCP_SERVERS` config (a JSON/env list of stdio MCP commands) so the researcher can additionally pull from, e.g., a filesystem or finance MCP server without code edits, and have the writer also emit a structured `report.json` (ticker, profitability timeline, buy-window recommendation) so the report is consumable by other apps. -> 20260616-141818-for-the-stock-agents-project-integration
000049 2026-06-17 14:55 [ok] For the stock-agents project: [Integration] Pluggable MCP tool sources + a machine-readable report export — The pipeline hardwires the DuckDuckGo MCP server in `graph.py`. Add an `MCP_SERVERS` config (a JSON/env list of stdio MCP commands) so the researcher can additionally pull from, e.g., a filesystem or finance MCP server without code edits, and have the writer also emit a structured `report.json` (ticker, profitability timeline, buy-window recommendation) so the report is consumable by other apps. -> in-place-direct
