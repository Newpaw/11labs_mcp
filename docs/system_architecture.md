# Call Logger System Architecture

## 1. Purpose

This system serves two roles at the same time:

1. **MCP Tool Server Role**  
   Exposes MCP tools (currently `log_call`) for AI-agent workflows.

2. **Call Registry Role**  
   Stores structured call records in SQLite and exposes them for visualization:
   - Web dashboard on `/`
   - JSON API on `/api/calls`
   - In future: data consumed by **MojeO2 app**

Current telephony and AI stack (as provided):
- **Telephony ingress now:** Twilio
- **Telephony ingress target:** O2 SIP trunk
- **AI agent stack:** ElevenLabs (STT, TTS, ASR, LLM, tool calling)

---

## 2. High-Level Architecture

```mermaid
flowchart LR
    A[Caller] --> B[Twilio Voice Ingress]
    B --> C[ElevenLabs AI Agent\nSTT / ASR / LLM / TTS]
    C -->|MCP tool call: log_call| D[MCP Server\ncall_logger_server.py]
    D -->|INSERT / SELECT| E[(SQLite\n data/calls.db)]
    D --> F[Web UI /\nindex.html]
    D --> G[JSON API\n/api/calls]
    G --> H[Future: MojeO2 App]

    B -. future migration .-> I[O2 SIP Trunk]
    I -. replaces Twilio ingress .-> C
```

---

## 3. Component Responsibilities

### 3.1 Telephony Layer
- Accept inbound/outbound call audio and signaling.
- Today this is done via **Twilio**.
- Planned migration path is **O2 SIP trunk** with equivalent call-routing behavior.

### 3.2 AI Agent Layer (ElevenLabs)
- Handles speech/audio pipeline and reasoning:
  - STT/ASR for understanding caller speech
  - LLM for intent/reason classification or task logic
  - TTS for responses back to caller
- Uses MCP tool calls to persist structured outcomes into this server.

### 3.3 MCP + Call Registry Server (`call_logger_server.py`)
- Provides the MCP tool:
  - `log_call(caller_name, caller_number, callee_number, risk_level, reason)`
- Provides HTTP routes:
  - `/` -> HTML dashboard (`index.html`)
  - `/api/calls` -> JSON list of calls
  - `/mcp` -> Streamable HTTP MCP endpoint
- Writes and reads call records from SQLite.

### 3.4 Data Storage
- Database: `data/calls.db`
- Table: `calls`
- Primary purpose: audit-friendly, structured registry of finalized call metadata.

---

## 4. Data Model

`calls` table columns:
- `id` (INTEGER, PK, AUTOINCREMENT)
- `caller_name` (TEXT, required)
- `caller_number` (TEXT, required)
- `callee_number` (TEXT, required)
- `risk_level` (TEXT, required; allowed: `low`, `medium`, `high`)
- `reason` (TEXT, required)
- `created_at` (TEXT, UTC ISO timestamp)

Validation behavior:
- Empty values for required text fields are rejected.
- `risk_level` is normalized to lowercase.
- Typo compatibility: `higt` is normalized to `high`.
- Existing databases are auto-migrated by adding missing columns when possible.

---

## 5. Runtime Flow (Detailed)

```mermaid
sequenceDiagram
    participant Caller
    participant Telco as Twilio (now) / O2 SIP (future)
    participant Agent as ElevenLabs Agent
    participant MCP as call_logger_server.py
    participant DB as SQLite calls.db
    participant UI as Dashboard/API Consumer

    Caller->>Telco: Voice call
    Telco->>Agent: RTP/audio stream + call metadata
    Agent->>Agent: STT/ASR + LLM reasoning + TTS responses
    Agent->>MCP: MCP tools/call: log_call(...)
    MCP->>DB: INSERT INTO calls(...)
    DB-->>MCP: success
    MCP-->>Agent: "Call successfully logged."

    UI->>MCP: GET /api/calls?limit=...
    MCP->>DB: SELECT ... ORDER BY id DESC LIMIT ...
    DB-->>MCP: call rows
    MCP-->>UI: JSON response
```

---

## 6. API and Interface Contracts

### 6.1 MCP Tool Contract
- Tool: `log_call`
- Required arguments:
  - `caller_name`
  - `caller_number`
  - `callee_number`
  - `risk_level` (`low|medium|high`)
  - `reason`

Expected usage:
- Called by AI orchestration when a call is ready to be persisted.
- Should be called once per finalized call summary (idempotency strategy can be added later if needed).

### 6.2 HTTP Dashboard Contract
- `GET /` returns HTML UI.
- UI polls `GET /api/calls?limit=500` every 30 seconds by default.
- Intended as operations/audit view and base for future product integration.

### 6.3 HTTP API Contract
- `GET /api/calls?limit={n}`
- `n` min: 1, max: 1000
- Response:
  - `count`
  - `calls[]` with all fields from the data model

---

## 7. Current vs Future State

### Current
- Voice ingress: Twilio
- Agent runtime: ElevenLabs
- Persistence and serving: local SQLite in MCP server
- Consumption: local dashboard + API

### Target
- Voice ingress migration from Twilio to **O2 SIP trunk**
- Call list consumed in **MojeO2 app**
- Same MCP/tool and data contracts preserved to reduce migration risk

---

## 8. Operational Notes

- Server startup auto-initializes and checks DB schema.
- If DB is read-only and missing required new columns, writes will fail with clear error.
- Reads still return compatible data format where possible.
- Risk classification is currently passed from agent/tool caller; model-driven auto-classification can be added later.

---

## 9. Recommended Next Steps

1. Add authenticated access before exposing `/api/calls` publicly.
2. Add pagination (`offset`/cursor) for large call histories.
3. Add `call_external_id` (Twilio SID / future SIP Call-ID) for traceability.
4. Add webhook ingestion endpoint if you want direct telephony event correlation.
5. Define MojeO2 integration contract (schema + auth + refresh model).
