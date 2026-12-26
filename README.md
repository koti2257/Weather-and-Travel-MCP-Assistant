# Weather and Travel MCP Assistant

A multi-server **Model Context Protocol (MCP)** assistant built with **Python**, **MCP Python SDK (v2 `MCPServer`)**, **FastAPI**, **Google Gemini**, and an interactive **Web Studio UI**.

It demonstrates how an AI agent discovers tools dynamically from **multiple independent MCP servers** at runtime, invokes them over **JSON-RPC 2.0 (STDIO)**, observes results in a controlled **ReAct loop**, and produces transparent, grounded recommendations.

---

## Why This Project Exists (The Problem MCP Solves)

Without MCP, connecting $M$ AI apps to $N$ external services requires **$M \times N$ custom integrations** — every app re-implements schemas, routing, auth, and error handling.

With MCP (**"USB-C for AI"**), you build each capability **once** as an MCP server (**$M + N$**). The exact same Weather and Travel MCP servers used by this FastAPI app can be plugged into Cursor AI, Claude Desktop, or any other MCP host without rewriting tool code.

---

## Architecture Overview

```mermaid
flowchart LR
    User["User (Web UI / Swagger / curl)"] --> API["FastAPI Host\n(app/main.py, app/routes.py)"]
    API --> Agent["Gemini ReAct Agent\n(agents/agent.py)"]
    Agent --> Adapter["Schema Adapter\n(agents/tool_adapter.py)"]
    Agent <--> Client["Multi-Server MCP Client\n(mcp_client/client.py + registry.py)"]

    Client <-->|"JSON-RPC 2.0 (STDIO)"| WS["Weather MCP Server\n(subprocess)"]
    Client <-->|"JSON-RPC 2.0 (STDIO)"| TS["Travel MCP Server\n(subprocess)"]

    WS --> API1["Open-Meteo API\n(free, no key)"]
    TS --> API2["OpenStreetMap Nominatim + Overpass\n(free, no key)"]
```

### Who Plays Each MCP Role in This Codebase?

| MCP Concept | File(s) | Responsibility |
| :--- | :--- | :--- |
| **MCP Host** | `app/main.py`, `agents/agent.py` | Owns the FastAPI server, lifecycle, Gemini LLM, and ReAct loop. |
| **MCP Client** | `mcp_client/client.py`, `mcp_client/registry.py` | Pure protocol plumbing: opens 1:1 `ClientSession`s, runs JSON-RPC, enforces timeouts, and namespaces tools. **Zero AI logic.** |
| **MCP Server 1** | `mcp_servers/weather_server/server.py` | Independent subprocess exposing weather tools, a resource, and a prompt. |
| **MCP Server 2** | `mcp_servers/travel_server/server.py` | Independent subprocess exposing travel tools, a resource, and a prompt. |
| **Schema Bridge** | `agents/tool_adapter.py` | Converts MCP JSON Schema into Gemini-compatible `FunctionDeclaration` schemas. |
| **Server Config** | `config/mcp_servers.json` | Declarative registry of MCP servers (add/disable servers with zero agent edits). |

> **Three live processes at runtime:** When FastAPI starts, it launches the **Weather** and **Travel** MCP servers as separate child Python subprocesses. They communicate strictly via **JSON-RPC 2.0 over `stdin`/`stdout` pipes** — no direct Python imports between the agent and the servers.

---

## How a Request Works End-to-End

Example query: *"Check the weather in Hyderabad tomorrow and suggest whether it is suitable for an outdoor trip."*

```mermaid
sequenceDiagram
    actor User
    participant API as FastAPI Host
    participant Agent as Gemini Agent (ReAct)
    participant Client as MCP Client + Registry
    participant WS as Weather MCP Server
    participant TS as Travel MCP Server

    Note over API,TS: Startup (lifespan hook)
    API->>Client: connect_all()
    Client->>WS: spawn STDIO + initialize + tools/list
    WS-->>Client: 3 weather tools
    Client->>TS: spawn STDIO + initialize + tools/list
    TS-->>Client: 4 travel tools

    Note over User,TS: Runtime (POST /api/v1/chat)
    User->>API: Natural-language query
    API->>Agent: run(query)
    Agent->>Agent: Sanitize MCP schemas -> Gemini FunctionDeclarations
    Agent->>Agent: Gemini Call #1 requests tool calls (does NOT execute them)
    Agent->>Client: call_tool("weather__get_weather_forecast", ...)
    Client->>WS: JSON-RPC tools/call("get_weather_forecast", ...)
    WS-->>Client: Forecast JSON + data_source
    Agent->>Client: call_tool("travel__estimate_trip_suitability", ...)
    Client->>TS: JSON-RPC tools/call("estimate_trip_suitability", ...)
    TS-->>Client: Suitability JSON + attractions + data_source
    Agent->>Agent: Gemini Call #2 synthesizes observations into final answer
    API-->>User: Answer + tool badges + full ReAct trace
```

### Important Engineering Details (Great for Explaining in Interviews)

1. **Tool Namespacing (`<server>__<tool>`):** `mcp_client/registry.py` maps namespaced tool names (e.g., `weather__get_weather_forecast`) back to `(server_name, original_name)` so two servers can never collide.
2. **Never `print()` to `stdout` in STDIO Servers:** In STDIO transport, `stdout` *is* the JSON-RPC wire protocol. All server logs write strictly to `sys.stderr`.
3. **Controlled ReAct Loop (`automatic_function_calling=disable`):** Gemini only *proposes* tool calls. Our controller in `agents/agent.py` intercepts every call, routes it through MCP, handles errors as observations, enforces `max_iterations`, and records the step-by-step trace.
4. **JSON Schema Sanitization:** `agents/tool_adapter.py` recursively strips unsupported keys (`$schema`, `additionalProperties`, `title`, `default`) and unwraps Pydantic `anyOf: [type, null]` branches so Gemini accepts MCP schemas cleanly.
5. **Failure Isolation & Clean Shutdown:** Each server connects inside its own `try/except` so one failing server does not take down the host. Transports are entered in the caller's task via `AsyncExitStack` so `anyio` cancel scopes exit cleanly on shutdown.
6. **Data Source Honesty:** Every tool response includes `"data_source"`:
   - `"live"` — real-time response from Open-Meteo or OpenStreetMap
   - `"derived"` — computed from live data (e.g., rule-based advisories, Haversine route distance)
   - `"mock"` — flagged fallback sample data used only if an external API is unreachable and `ALLOW_MOCK_FALLBACK=true`
7. **Zero-Code Extensibility:** Set `"enabled": false` or add a new server in `config/mcp_servers.json` — the agent discovers the updated catalog automatically at startup.
8. **`mcp` v2 + v1 Compatibility:** Both servers use `MCPServer` (`mcp >= 2.0`) with a fallback import to `FastMCP` (`mcp < 2.0`), and the client reads both snake_case (v2) and camelCase (v1) schema/result fields.

---

## Exposed MCP Capabilities (All 3 Primitives)

| Server | Tools *(model-controlled)* | Resource *(app-controlled)* | Prompt *(user-controlled)* |
| :--- | :--- | :--- | :--- |
| **Weather** (`weather`) | `get_current_weather(city)`<br>`get_weather_forecast(city, date)`<br>`get_weather_alerts(city)` | `weather://advisory-thresholds` | `weather_trip_brief(city, date)` |
| **Travel** (`travel`) | `search_tourist_places(city, limit)`<br>`search_nearby_attractions(city, category)`<br>`get_travel_information(source, destination)`<br>`estimate_trip_suitability(city, date)` | `travel://packing-checklist/outdoor` | `day_trip_planner_prompt(city, date)` |

---

## Project Structure

```text
Weather-and-Travel-MCP-Assistant/
├── app/
│   ├── main.py                  # FastAPI factory, lifespan (connect/close MCP), static UI mount
│   ├── routes.py                # REST API routes (/health, /tools, /resources, /prompts, /chat)
│   └── static/                  # Interactive Web Studio UI (HTML, CSS, vanilla JS — no build step)
│       ├── index.html
│       ├── styles.css
│       └── app.js
├── agents/
│   ├── agent.py                 # Gemini ReAct loop, error handling, max_iterations, tracing
│   ├── prompts.py               # System instructions & current date injection
│   └── tool_adapter.py          # MCP JSON Schema -> Gemini FunctionDeclaration sanitizer
├── mcp_client/
│   ├── client.py                # MultiServerMCPClient (STDIO + Streamable HTTP, AsyncExitStack)
│   ├── registry.py              # ToolRegistry (namespacing & server routing map)
│   └── exceptions.py            # Custom MCP connection/timeout/tool errors
├── mcp_servers/
│   ├── weather_server/
│   │   ├── server.py            # Weather MCPServer (3 tools, 1 resource, 1 prompt)
│   │   └── service.py           # Async Open-Meteo client + rule-based alerts + mock fallback
│   └── travel_server/
│       ├── server.py            # Travel MCPServer (4 tools, 1 resource, 1 prompt)
│       └── service.py           # Async OpenStreetMap client + suitability scoring + mock fallback
├── models/
│   ├── api_models.py            # FastAPI request/response Pydantic models
│   ├── weather_models.py        # Weather tool output schemas
│   └── travel_models.py         # Travel tool output schemas
├── tools/
│   └── validators.py            # City validation, date parsing, Haversine distance helpers
├── config/
│   ├── settings.py              # Pydantic BaseSettings (.env loader & validation)
│   └── mcp_servers.json         # Declarative MCP server configuration
├── tests/
│   ├── unit/                    # Validators, services, schema adapter, ReAct loop tests
│   └── integration/             # Client registry/timeouts, FastAPI E2E, live STDIO tests
├── .env.example                 # Safe template (never commit real .env!)
├── .gitignore                   # Excludes .env, .venv, caches, logs
├── pyproject.toml
└── requirements.txt
```

---

## External APIs & Keys

| Service | Key Required? | Free Tier / Notes |
| :--- | :--- | :--- |
| **Google Gemini API** (`gemini-3.5-flash-lite`) | **Yes** (`GEMINI_API_KEY`) | Free tier available via Google AI Studio (rate-limited). |
| **Open-Meteo** | **No** | Free weather forecast & geocoding for non-commercial use. |
| **OpenStreetMap (Nominatim + Overpass)** | **No** | Free POI search; requires a custom `User-Agent` and fair-use rate limits. |

---

## Quick Start (Windows PowerShell)

```powershell
# 1. Clone the repository
git clone https://github.com/koti2257/Weather-and-Travel-MCP-Assistant.git
cd Weather-and-Travel-MCP-Assistant

# 2. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment variables
Copy-Item .env.example .env
# Open .env and set GEMINI_API_KEY=your_real_key_here

# 5. Run the automated test suite (no Gemini API key required)
pytest -v

# 6. Start the FastAPI server + Web Studio UI
uvicorn app.main:app --reload
```

Open:
- **Web Studio UI:** `http://127.0.0.1:8000/`
- **Swagger API Docs:** `http://127.0.0.1:8000/docs`

> **Tip:** `uvicorn --reload` watches `.py` files, not `.env`. Whenever you edit `.env`, press `Ctrl+C` and restart `uvicorn`.

---

## Interactive Web UI Features

- **Live MCP Status Bar:** Shows connected MCP server count and Gemini key readiness.
- **Tools Tab (`Try Tool`):** Auto-generates form inputs from each discovered tool's JSON Schema so you can invoke MCP servers directly *without spending Gemini tokens*.
- **Resources Tab (`Read URI`):** Reads live JSON resources from connected servers.
- **Prompts Tab (`Load Prompt`):** Renders server-side prompt templates straight into the chat composer.
- **Chat & ReAct Trace Inspector:** Displays tool-call badges, `source: live/derived/mock` provenance badges, and an expandable step-by-step ReAct trace showing every iteration, tool argument, and observation.

---

## API Endpoints

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/` | Weather & Travel MCP Studio web UI |
| `GET` | `/api/v1/health` | Server health, Gemini config status, MCP server statuses |
| `GET` | `/api/v1/tools` | Dynamically discovered tools across all connected servers |
| `POST` | `/api/v1/tools/call` | Invoke a discovered MCP tool directly (bypasses Gemini) |
| `GET` | `/api/v1/resources` | List MCP resources exposed by connected servers |
| `POST` | `/api/v1/resources/read` | Read a specific MCP resource URI |
| `GET` | `/api/v1/prompts` | List MCP prompt templates exposed by connected servers |
| `POST` | `/api/v1/prompts/get` | Render an MCP prompt template |
| `POST` | `/api/v1/chat` | Run the Gemini ReAct agent against connected MCP servers |

### Example `POST /api/v1/chat`

Request:
```json
{
  "query": "Check the weather in Hyderabad tomorrow and suggest whether it is suitable for an outdoor trip.",
  "max_iterations": 6
}
```

Test directly from PowerShell:
```powershell
# Health check
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health | ConvertTo-Json -Depth 4

# Direct MCP tool call (zero Gemini tokens)
$body = @{ tool_name = "weather__get_weather_forecast"; arguments = @{ city = "Hyderabad"; date = "tomorrow" } } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/tools/call -ContentType "application/json" -Body $body

# Full Gemini + multi-server ReAct chat
$chat = @{ query = "Check the weather in Hyderabad tomorrow and suggest whether it is suitable for an outdoor trip." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/chat -ContentType "application/json" -Body $chat | ConvertTo-Json -Depth 5
```

---

## Testing MCP Directly (Without FastAPI or Gemini)

```powershell
python -c "import asyncio, json; from config.settings import get_settings; from mcp_client.client import MultiServerMCPClient
async def demo():
    async with MultiServerMCPClient.from_config_file(get_settings().resolved_mcp_config_path) as c:
        print('SERVERS:', [(s.name, s.connected, s.tool_count) for s in c.get_statuses()])
        print('TOOLS:', [t.namespaced_name for t in c.get_discovered_tools()])
        print('RESULT:', json.dumps(await c.call_tool('weather__get_weather_forecast', {'city': 'Hyderabad', 'date': 'tomorrow'}), indent=2))
asyncio.run(demo())"
```

Run the full automated suite (unit + mocked integration + FastAPI E2E + live STDIO multi-server test):
```powershell
pytest -v
```

---

## Security & Git Hygiene

- `.env` is explicitly excluded by `.gitignore` — **never commit API keys or credentials**.
- Share configuration safely via `.env.example`.
- All external HTTP calls enforce timeouts and city/date input validation via `tools/validators.py`.
- The web UI escapes HTML before rendering Markdown to prevent XSS from untrusted tool outputs.

---

## License

Open-source for learning and portfolio use.
