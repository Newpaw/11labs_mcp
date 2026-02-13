from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Annotated, Literal
from uuid import uuid4

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field

DB_PATH = os.environ.get(
    "CALLS_DB_PATH", os.path.join(os.path.dirname(__file__), "calls.db")
)

STATE_INIT = "INIT"
STATE_IDENTITY = "IDENTITY"
STATE_GOAL = "GOAL"
STATE_PARAMETERS = "PARAMETERS"
STATE_PRIORITY = "PRIORITY"
STATE_SUMMARY = "SUMMARY"
STATE_CLOSED = "CLOSED"

STEP_IDENTITY = "identity_check"
STEP_GOAL = "goal_capture"
STEP_PARAMETERS = "parameters_capture"
STEP_PRIORITY = "priority_classification"
STEP_SUMMARY = "summary"

FRAUD_INDICATORS = {
    "fraud_suspected",
    "identity_theft",
    "stolen_card",
    "account_takeover",
    "fake_identity",
}

SENSITIVE_KEYS = {
    "ssn",
    "social_security",
    "credit_card",
    "card_number",
    "bank_account",
    "routing",
    "passport",
    "driver_license",
    "tax_id",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Database:
    path: str

    @contextmanager
    def connect(self) -> sqlite3.Connection:
        if self.path not in {":memory:", ""}:
            directory = os.path.dirname(os.path.abspath(self.path))
            if directory and not os.path.exists(directory):
                os.makedirs(directory, exist_ok=True)
            if os.path.isdir(self.path):
                raise RuntimeError(
                    "Database path points to a directory. "
                    "If you are using Docker with a file bind mount, create the "
                    "file on the host first (e.g., `touch calls.db`) or mount the "
                    "directory and set CALLS_DB_PATH to a file inside it."
                )
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_db(db: Database) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS contacts (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                company TEXT,
                role TEXT,
                phone TEXT,
                email TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS calls (
                id TEXT PRIMARY KEY,
                contact_id TEXT NOT NULL,
                incoming_number TEXT,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                goal TEXT,
                priority TEXT,
                risk_flag INTEGER DEFAULT 0,
                risk_note TEXT,
                summary TEXT,
                FOREIGN KEY(contact_id) REFERENCES contacts(id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS call_events (
                id TEXT PRIMARY KEY,
                call_id TEXT NOT NULL,
                step_type TEXT NOT NULL,
                content_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(call_id) REFERENCES calls(id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                call_id TEXT NOT NULL,
                owner TEXT NOT NULL,
                action TEXT NOT NULL,
                due_date TEXT,
                status TEXT NOT NULL,
                FOREIGN KEY(call_id) REFERENCES calls(id)
            )
            """
        )


class ContactRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create_contact(self, name: str, company: str | None, role: str | None,
                       phone: str | None, email: str | None) -> str:
        contact_id = uuid4().hex
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO contacts (id, name, company, role, phone, email, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (contact_id, name, company, role, phone, email, utc_now()),
            )
        return contact_id

    def update_contact(self, contact_id: str, fields: dict[str, Any]) -> None:
        if not fields:
            return
        keys = sorted(fields.keys())
        columns = ", ".join(f"{key} = ?" for key in keys)
        values = [fields[key] for key in keys]
        with self._db.connect() as conn:
            conn.execute(
                f"UPDATE contacts SET {columns} WHERE id = ?",
                (*values, contact_id),
            )

    def get_contact(self, contact_id: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM contacts WHERE id = ?", (contact_id,)
            ).fetchone()
        return dict(row) if row else None


class CallRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create_call(self, contact_id: str, incoming_number: str | None) -> str:
        call_id = uuid4().hex
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO calls (id, contact_id, incoming_number, started_at)
                VALUES (?, ?, ?, ?)
                """,
                (call_id, contact_id, incoming_number, utc_now()),
            )
        return call_id

    def get_call(self, call_id: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
        return dict(row) if row else None

    def set_goal(self, call_id: str, goal: str) -> None:
        with self._db.connect() as conn:
            conn.execute("UPDATE calls SET goal = ? WHERE id = ?", (goal, call_id))

    def set_priority(self, call_id: str, priority: str,
                     risk_flag: int, risk_note: str | None) -> None:
        with self._db.connect() as conn:
            conn.execute(
                """
                UPDATE calls
                SET priority = ?, risk_flag = ?, risk_note = ?
                WHERE id = ?
                """,
                (priority, risk_flag, risk_note, call_id),
            )

    def close_call(self, call_id: str, summary: str) -> None:
        with self._db.connect() as conn:
            conn.execute(
                """
                UPDATE calls
                SET summary = ?, ended_at = ?
                WHERE id = ?
                """,
                (summary, utc_now(), call_id),
            )

    def add_event(self, call_id: str, step_type: str, content: dict[str, Any]) -> str:
        event_id = uuid4().hex
        content_json = json.dumps(content, sort_keys=True)
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO call_events (id, call_id, step_type, content_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (event_id, call_id, step_type, content_json, utc_now()),
            )
        return event_id

    def list_events(self, call_id: str) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM call_events
                WHERE call_id = ?
                ORDER BY created_at ASC
                """,
                (call_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_latest_event(self, call_id: str, step_type: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM call_events
                WHERE call_id = ? AND step_type = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (call_id, step_type),
            ).fetchone()
        return dict(row) if row else None


class TaskRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create_tasks(self, call_id: str, tasks: list[dict[str, Any]]) -> int:
        if not tasks:
            return 0
        with self._db.connect() as conn:
            for task in tasks:
                conn.execute(
                    """
                    INSERT INTO tasks (id, call_id, owner, action, due_date, status)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uuid4().hex,
                        call_id,
                        task["owner"],
                        task["action"],
                        task.get("due_date"),
                        task["status"],
                    ),
                )
        return len(tasks)

    def list_tasks(self, call_id: str) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tasks
                WHERE call_id = ?
                ORDER BY due_date IS NULL, due_date, owner, action
                """,
                (call_id,),
            ).fetchall()
        return [dict(row) for row in rows]


class ContactInput(BaseModel):
    name: str = Field(..., min_length=1)
    company: str | None = None
    role: str | None = None
    phone: str | None = None
    email: str | None = None


class StartCallResult(BaseModel):
    call_id: str
    contact_id: str
    state: str


class IdentityContent(BaseModel):
    verified: bool
    verification_method: Literal[
        "knowledge_based", "callback", "document", "other"
    ]
    name: str | None = None
    company: str | None = None
    role: str | None = None
    phone: str | None = None
    email: str | None = None
    notes: str | None = None


class GoalContent(BaseModel):
    goal: str = Field(..., min_length=1)


class ParametersContent(BaseModel):
    parameters: dict[str, Any]
    notes: str | None = None


class PriorityContent(BaseModel):
    time_constraint: Literal[
        "immediate", "today", "this_week", "this_month", "flexible"
    ]
    impact: Literal["critical", "high", "medium", "low"]
    risk_indicators: list[str] = Field(default_factory=list)


class PriorityResult(BaseModel):
    priority: Literal["CRITICAL", "HIGH", "MID", "LOW"]
    justification: str


class IdentityStep(BaseModel):
    step_type: Literal["identity_check"]
    content: IdentityContent


class GoalStep(BaseModel):
    step_type: Literal["goal_capture"]
    content: GoalContent


class ParametersStep(BaseModel):
    step_type: Literal["parameters_capture"]
    content: ParametersContent


class PriorityStep(BaseModel):
    step_type: Literal["priority_classification"]
    content: PriorityContent


StepInput = Annotated[
    IdentityStep | GoalStep | ParametersStep | PriorityStep,
    Field(discriminator="step_type"),
]


class RecordStepResult(BaseModel):
    call_id: str
    step_type: str
    stored_at: str
    next_step: str
    priority: str | None = None
    justification: str | None = None


class TaskInput(BaseModel):
    owner: str = Field(..., min_length=1)
    action: str = Field(..., min_length=1)
    due_date: str | None = None
    status: Literal["open", "in_progress", "blocked", "done"] = "open"


class CloseCallResult(BaseModel):
    call_id: str
    ended_at: str
    summary: str
    tasks_created: int


def classify_priority(
    time_constraint: str, impact: str, risk_indicators: list[str]
) -> PriorityResult:
    reasons: list[str] = []
    risk_indicators_sorted = sorted(set(risk_indicators))

    if any(indicator in FRAUD_INDICATORS for indicator in risk_indicators_sorted):
        reasons.append("fraud risk detected")
        return PriorityResult(priority="CRITICAL", justification="; ".join(reasons))

    impact_score = {
        "critical": 3,
        "high": 2,
        "medium": 1,
        "low": 0,
    }[impact]
    time_score = {
        "immediate": 3,
        "today": 3,
        "this_week": 2,
        "this_month": 1,
        "flexible": 0,
    }[time_constraint]
    risk_score = 1 if risk_indicators_sorted else 0

    if risk_indicators_sorted:
        reasons.append(f"risk indicators: {', '.join(risk_indicators_sorted)}")
    reasons.append(f"time constraint: {time_constraint}")
    reasons.append(f"impact: {impact}")

    total = impact_score + time_score + risk_score
    if impact == "critical" or total >= 5:
        priority = "CRITICAL"
    elif total >= 4:
        priority = "HIGH"
    elif total >= 2:
        priority = "MID"
    else:
        priority = "LOW"

    return PriorityResult(priority=priority, justification="; ".join(reasons))


def find_sensitive_keys(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, nested in value.items():
            if key.lower() in SENSITIVE_KEYS:
                found.add(key)
            found.update(find_sensitive_keys(nested))
    elif isinstance(value, list):
        for item in value:
            found.update(find_sensitive_keys(item))
    return found


def parse_event_content(event: dict[str, Any]) -> dict[str, Any]:
    return json.loads(event["content_json"])


def identity_verified(call_repo: CallRepository, call_id: str) -> bool:
    event = call_repo.get_latest_event(call_id, STEP_IDENTITY)
    if not event:
        return False
    payload = parse_event_content(event)
    return bool(payload.get("verified"))


def get_required_step(call_repo: CallRepository, call_id: str) -> str:
    call = call_repo.get_call(call_id)
    if not call:
        raise ToolError(f"Unknown call_id: {call_id}")
    if call.get("ended_at"):
        return STATE_CLOSED

    events = call_repo.list_events(call_id)
    step_types = [event["step_type"] for event in events]

    if STEP_SUMMARY in step_types:
        return STATE_CLOSED
    if STEP_PRIORITY in step_types:
        return STEP_SUMMARY
    if STEP_PARAMETERS in step_types:
        return STEP_PRIORITY
    if STEP_GOAL in step_types:
        return STEP_PARAMETERS
    if STEP_IDENTITY in step_types:
        return STEP_GOAL if identity_verified(call_repo, call_id) else STEP_IDENTITY
    return STEP_IDENTITY


def enforce_guardrails(
    call_repo: CallRepository,
    call_id: str,
    step_type: str,
    content: dict[str, Any],
) -> None:
    required = get_required_step(call_repo, call_id)
    if required == STATE_CLOSED:
        raise ToolError("Call is already closed")
    if required != step_type:
        raise ToolError(
            f"Step out of order. Expected '{required}', received '{step_type}'."
        )

    verified = identity_verified(call_repo, call_id)
    if step_type != STEP_IDENTITY and not verified:
        raise ToolError("Identity verification required before continuing")

    if step_type == STEP_PARAMETERS:
        sensitive = find_sensitive_keys(content)
        if sensitive and not verified:
            raise ToolError(
                "Sensitive data blocked: identity verification incomplete."
            )

    if step_type == STEP_PRIORITY:
        indicators = content.get("risk_indicators") or []
        if any(indicator in FRAUD_INDICATORS for indicator in indicators):
            raise ToolError("Fraud indicators detected. Flow interrupted.")


def generate_summary(
    call: dict[str, Any],
    contact: dict[str, Any],
    events: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
) -> str:
    latest_by_step: dict[str, dict[str, Any]] = {}
    for event in events:
        latest_by_step[event["step_type"]] = parse_event_content(event)

    goal = call.get("goal") or "not captured"
    parameters = latest_by_step.get(STEP_PARAMETERS, {}).get("parameters")
    parameters_json = (
        json.dumps(parameters, sort_keys=True) if parameters is not None else "none"
    )
    priority = call.get("priority") or "unset"
    priority_justification = latest_by_step.get(STEP_PRIORITY, {}).get(
        "justification", ""
    )
    risk_note = call.get("risk_note") or "none"
    risk_flag = "YES" if call.get("risk_flag") else "NO"

    lines = [
        f"Call ID: {call['id']}",
        f"Contact: {contact.get('name')} | {contact.get('company')} | {contact.get('role')}",
        f"Phone: {contact.get('phone')} | Email: {contact.get('email')}",
        f"Incoming number: {call.get('incoming_number') or 'unknown'}",
        f"Started at: {call.get('started_at')}",
        f"Goal: {goal}",
        f"Parameters: {parameters_json}",
        f"Priority: {priority}",
    ]

    if priority_justification:
        lines.append(f"Priority justification: {priority_justification}")

    lines.append(f"Risk flag: {risk_flag} | Risk note: {risk_note}")

    if tasks:
        lines.append("Tasks:")
        for task in tasks:
            due = task.get("due_date") or "no due date"
            lines.append(
                f"- {task.get('owner')}: {task.get('action')} (due {due}, {task.get('status')})"
            )
    else:
        lines.append("Tasks: none")

    return "\n".join(lines)


db = Database(DB_PATH)
init_db(db)
contact_repo = ContactRepository(db)
call_repo = CallRepository(db)
task_repo = TaskRepository(db)

mcp = FastMCP(name="CallOps Server")


@mcp.tool
def start_call(contact: ContactInput, incoming_number: str | None = None) -> StartCallResult:
    """Start a new call and create the initial contact and call records."""
    contact_id = contact_repo.create_contact(
        name=contact.name,
        company=contact.company,
        role=contact.role,
        phone=contact.phone,
        email=contact.email,
    )
    call_id = call_repo.create_call(contact_id, incoming_number)
    return StartCallResult(call_id=call_id, contact_id=contact_id, state=STATE_INIT)


@mcp.tool
def record_step(call_id: str, step: StepInput) -> RecordStepResult:
    """Persist a structured call step in order (identity, goal, parameters, priority)."""
    call = call_repo.get_call(call_id)
    if not call:
        raise ToolError(f"Unknown call_id: {call_id}")

    step_type = step.step_type
    content = step.content.model_dump()

    enforce_guardrails(call_repo, call_id, step_type, content)

    if step_type == STEP_IDENTITY:
        updates = {k: v for k, v in content.items() if k in {"name", "company", "role", "phone", "email"} and v}
        if updates:
            contact_repo.update_contact(call["contact_id"], updates)
        call_repo.add_event(call_id, STEP_IDENTITY, content)

    elif step_type == STEP_GOAL:
        call_repo.set_goal(call_id, content["goal"])
        call_repo.add_event(call_id, STEP_GOAL, content)

    elif step_type == STEP_PARAMETERS:
        call_repo.add_event(call_id, STEP_PARAMETERS, content)

    elif step_type == STEP_PRIORITY:
        result = classify_priority(
            time_constraint=content["time_constraint"],
            impact=content["impact"],
            risk_indicators=content.get("risk_indicators", []),
        )
        risk_indicators = sorted(set(content.get("risk_indicators", [])))
        risk_flag = 1 if risk_indicators else 0
        risk_note = ", ".join(risk_indicators) if risk_indicators else None
        call_repo.set_priority(call_id, result.priority, risk_flag, risk_note)
        event_payload = {**content, **result.model_dump()}
        call_repo.add_event(call_id, STEP_PRIORITY, event_payload)
        next_step = get_required_step(call_repo, call_id)
        return RecordStepResult(
            call_id=call_id,
            step_type=step_type,
            stored_at=utc_now(),
            next_step=next_step,
            priority=result.priority,
            justification=result.justification,
        )

    next_step = get_required_step(call_repo, call_id)
    return RecordStepResult(
        call_id=call_id,
        step_type=step_type,
        stored_at=utc_now(),
        next_step=next_step,
    )


@mcp.tool
def close_call(call_id: str, tasks: list[TaskInput] | None = None) -> CloseCallResult:
    """Close the call, persist tasks, and generate a deterministic summary."""
    call = call_repo.get_call(call_id)
    if not call:
        raise ToolError(f"Unknown call_id: {call_id}")

    required = get_required_step(call_repo, call_id)
    if required == STATE_CLOSED:
        summary = call.get("summary") or ""
        ended_at = call.get("ended_at") or ""
        return CloseCallResult(
            call_id=call_id,
            ended_at=ended_at,
            summary=summary,
            tasks_created=0,
        )

    if required != STEP_SUMMARY:
        raise ToolError(
            f"Call not ready to close. Expected '{required}' before summary."
        )

    task_payloads = [task.model_dump() for task in (tasks or [])]
    tasks_created = task_repo.create_tasks(call_id, task_payloads)

    contact = contact_repo.get_contact(call["contact_id"])
    if not contact:
        raise ToolError("Contact record missing for this call")

    events = call_repo.list_events(call_id)
    task_rows = task_repo.list_tasks(call_id)
    summary = generate_summary(call, contact, events, task_rows)

    call_repo.close_call(call_id, summary)
    call_repo.add_event(call_id, STEP_SUMMARY, {"summary": summary})

    closed = call_repo.get_call(call_id)
    return CloseCallResult(
        call_id=call_id,
        ended_at=closed.get("ended_at") if closed else utc_now(),
        summary=summary,
        tasks_created=tasks_created,
    )


if __name__ == "__main__":
    transport = os.environ.get("MCP_TRANSPORT", "stdio").lower()
    host = os.environ.get("MCP_HOST", "0.0.0.0")
    port = int(os.environ.get("MCP_PORT", "8000"))

    if transport == "http":
        mcp.run(transport="http", host=host, port=port)
    elif transport == "sse":
        mcp.run(transport="sse", host=host, port=port)
    else:
        mcp.run()
