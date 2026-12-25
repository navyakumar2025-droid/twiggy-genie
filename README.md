# Twiggy Genie (core)
    pip install -r requirements.txt && python app.py
Test token:
    curl -X POST localhost:8000/api/eval/token -d '{"diet":"veg","allergens":["peanut"],"city":"Mumbai","budget":500}'
MCP: http://localhost:8000/mcp with header `Authorization: Bearer <token>` (MCP Inspector, Streamable HTTP).

Assumptions: 20 km/h travel; `is_open` decides open/closed; 30 s per order stage; state is in memory.
Web app: http://localhost:8000 (test login demo@twiggy.test / demo12345). Set LLM_API_KEY (see .env.example).
Not built yet: database, streaming, evals, ARCHITECTURE.md, AI usage log.
## Feature status
Done: MCP tools, token endpoint, diet and allergen checks, deployment.
Not working: web chat. Missing: evals, database, streaming.
## AI usage log
Claude (AI) wrote the code and these docs. I uploaded and deployed them.
