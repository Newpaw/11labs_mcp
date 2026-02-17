import sqlite3
from datetime import datetime
from fastmcp import FastMCP
import os
os.makedirs("data", exist_ok=True)

# Create MCP server
mcp = FastMCP("Call Logger Server")

DB_PATH = "data/calls.db"



def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            caller_number TEXT NOT NULL,
            callee_number TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


init_db()


@mcp.tool()
def log_call(caller_number: str, callee_number: str, reason: str) -> str:
    """
    Stores call information (caller, callee, reason).
    """

    if not caller_number.strip():
        raise ValueError("caller_number must not be empty")

    if not callee_number.strip():
        raise ValueError("callee_number must not be empty")

    if not reason.strip():
        raise ValueError("reason must not be empty")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    timestamp = datetime.utcnow().isoformat()

    cursor.execute("""
        INSERT INTO calls (caller_number, callee_number, reason, created_at)
        VALUES (?, ?, ?, ?)
    """, (caller_number, callee_number, reason, timestamp))

    conn.commit()
    conn.close()

    return "Call successfully logged."


if __name__ == "__main__":
    # Run as HTTP server (streamable)
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=8000,
    )
