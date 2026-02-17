import sqlite3
from datetime import datetime
from fastmcp import FastMCP
import os
from pathlib import Path
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse

os.makedirs("data", exist_ok=True)

# Create MCP server
mcp = FastMCP("Call Logger Server")

DB_PATH = "data/calls.db"
INDEX_HTML_PATH = Path(__file__).with_name("index.html")
VALID_RISK_LEVELS = {"low", "medium", "high"}


def _get_existing_columns(cursor: sqlite3.Cursor, table: str) -> set[str]:
    cursor.execute(f"PRAGMA table_info({table})")
    return {row[1] for row in cursor.fetchall()}


def _ensure_column(cursor: sqlite3.Cursor, table: str, column: str, definition: str) -> bool:
    existing_columns = _get_existing_columns(cursor, table)
    if column in existing_columns:
        return True

    try:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        return True
    except sqlite3.OperationalError as exc:
        if "readonly" in str(exc).lower():
            return False
        raise


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            caller_name TEXT NOT NULL,
            caller_number TEXT NOT NULL,
            callee_number TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # Handle upgrades for existing databases created before new fields were introduced.
    _ensure_column(cursor, "calls", "caller_name", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(cursor, "calls", "risk_level", "TEXT NOT NULL DEFAULT 'low'")

    conn.commit()
    conn.close()


init_db()


def _read_calls(limit: int = 200) -> list[dict[str, str | int]]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    columns = _get_existing_columns(cursor, "calls")

    select_columns = ["id", "caller_number", "callee_number", "reason", "created_at"]
    if "caller_name" in columns:
        select_columns.insert(1, "caller_name")
    if "risk_level" in columns:
        select_columns.insert(4, "risk_level")

    cursor.execute(
        f"SELECT {', '.join(select_columns)} FROM calls ORDER BY id DESC LIMIT ?",
        (limit,),
    )
    rows = cursor.fetchall()
    conn.close()

    return [
        {
            "id": row["id"],
            "caller_name": row["caller_name"] if "caller_name" in row.keys() else "",
            "caller_number": row["caller_number"],
            "callee_number": row["callee_number"],
            "risk_level": row["risk_level"] if "risk_level" in row.keys() else "low",
            "reason": row["reason"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


@mcp.tool()
def log_call(
    caller_name: str,
    caller_number: str,
    callee_number: str,
    risk_level: str,
    reason: str,
) -> str:
    """
    Stores call information (caller name, caller number, callee number, risk level, reason).
    """

    if not caller_name.strip():
        raise ValueError("caller_name must not be empty")

    if not caller_number.strip():
        raise ValueError("caller_number must not be empty")

    if not callee_number.strip():
        raise ValueError("callee_number must not be empty")

    normalized_risk_level = risk_level.strip().lower()
    if normalized_risk_level == "higt":
        normalized_risk_level = "high"

    if normalized_risk_level not in VALID_RISK_LEVELS:
        raise ValueError("risk_level must be one of: low, medium, high")

    if not reason.strip():
        raise ValueError("reason must not be empty")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    columns = _get_existing_columns(cursor, "calls")

    missing_required = [col for col in ("caller_name", "risk_level") if col not in columns]
    if missing_required:
        conn.close()
        missing = ", ".join(missing_required)
        raise ValueError(
            f"Database schema is missing: {missing}. "
            "Please run with write access once so migration can add required columns."
        )

    timestamp = datetime.utcnow().isoformat()

    cursor.execute("""
        INSERT INTO calls (caller_name, caller_number, callee_number, risk_level, reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (caller_name, caller_number, callee_number, normalized_risk_level, reason, timestamp))

    conn.commit()
    conn.close()

    return "Call successfully logged."


@mcp.custom_route("/", methods=["GET"])
async def dashboard(_request: Request):
    if not INDEX_HTML_PATH.exists():
        return PlainTextResponse("index.html file not found.", status_code=500)
    return FileResponse(INDEX_HTML_PATH)


@mcp.custom_route("/api/calls", methods=["GET"])
async def calls_api(request: Request):
    raw_limit = request.query_params.get("limit", "200").strip()
    try:
        limit = int(raw_limit)
    except ValueError:
        return PlainTextResponse("limit must be an integer", status_code=400)

    limit = max(1, min(limit, 1000))
    calls = _read_calls(limit=limit)
    return JSONResponse({"count": len(calls), "calls": calls})


if __name__ == "__main__":
    # Run as HTTP server (streamable)
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=8000,
    )
