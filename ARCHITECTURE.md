# Architecture
```mermaid
flowchart LR
  Browser --> Agent[Web agent] --> LLM[LLM API]
  Agent --> MCP[MCP server /mcp] --> Data[(JSON data + memory)]
  Client[MCP client] --> MCP
```
## Data model
Users, tokens, carts, confirmation ids and orders are in memory. Restaurants and dishes come from JSON.
## Trade-offs
No database, so a restart loses data. The model is never given place_order.
