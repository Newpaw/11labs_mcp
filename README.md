## CallOps FastMCP Server

Minimal FastMCP server for call intake workflows with SQLite persistence. The server exposes tools to start a call, persist structured steps, and close the call with a deterministic summary.

### What It Does
- **FSM flow**: `INIT → IDENTITY → GOAL → PARAMETERS → PRIORITY → SUMMARY → CLOSED`
- **Audit trail**: every step stored in `call_events`
- **SQLite storage**: `contacts`, `calls`, `call_events`, `tasks`
- **Guardrails**: blocks sensitive data until identity is verified and interrupts on fraud indicators

### Run With MCP Inspector (Recommended)
The FastMCP CLI provides a development mode that launches the MCP Inspector UI.

```bash
fastmcp dev app.py
```

In the MCP Inspector UI:
- Select **STDIO** as the transport
- Connect to the running server

### Run Without Inspector
```bash
python app.py
```

Or via FastMCP CLI:
```bash
fastmcp run app.py:mcp
```

### Optional HTTP Mode
If you want an HTTP server for remote access:
```bash
fastmcp run app.py:mcp --transport http --port 8000
```

### Docker
Build the image:
```bash
docker build -t callops-mcp .
```

Run with STDIO (default):
```bash
docker run --rm -it callops-mcp
```

Run with HTTP transport:
```bash
docker run --rm -p 8000:8000 -e MCP_TRANSPORT=http callops-mcp
```

Persist the SQLite DB on the host:
```bash
docker run --rm -it -v "$PWD/calls.db:/app/calls.db" callops-mcp
```
Note: ensure the host file exists first (Docker creates a directory if it doesn't):
```bash
touch calls.db
```

### Database Location
By default the SQLite DB is `calls.db` in this project directory. Override with:
```bash
export CALLS_DB_PATH=/path/to/calls.db
```

### Tools (High-Level)
- `start_call(contact, incoming_number)` → create contact + call
- `record_step(call_id, step)` → persist FSM step (`identity_check`, `goal_capture`, `parameters_capture`, `priority_classification`)
- `close_call(call_id, tasks)` → close and write final summary
