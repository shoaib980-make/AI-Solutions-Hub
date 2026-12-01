"""
AI Solutions Hub - Browser-Based Retell Web Call Alert Service
Generates urgent admin alerts for NEW HIGH/CRITICAL support inquiries and creates
authenticated Retell Web Call sessions on demand when an admin clicks Listen.
Never places PSTN phone calls and never exposes RETELL_API_KEY to the frontend.
"""

from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime, timezone
from typing import Any

import httpx

RETELL_CREATE_WEB_CALL_URL = "https://api.retellai.com/v2/create-web-call"
DEFAULT_RETELL_AGENT_ID = "agent_7615e6ae93ff886ba44559c012"

# In-process alert & active session tracking (supplements Supabase retell_call_logs)
_ALERT_STORE: dict[int | str, dict[str, Any]] = {}
_ACTIVE_WEB_CALLS: set[int | str] = set()
_SESSION_LOCK = asyncio.Lock()


def reset_in_memory_guard() -> None:
    """Clear in-memory alert/session tracking (for automated tests only)."""
    _ALERT_STORE.clear()
    _ACTIVE_WEB_CALLS.clear()


def should_create_urgent_alert(
    inquiry_type: str | None,
    priority: str | None,
    is_duplicate: bool = False,
) -> bool:
    """
    Create an urgent admin alert ONLY for non-duplicate support inquiries
    with HIGH or CRITICAL priority.
    """
    if is_duplicate:
        return False
    itype = (inquiry_type or "").strip().lower()
    prio = (priority or "").strip().lower()
    return itype == "support" and prio in ("high", "critical")


def summarize_issue(message: str | None, max_len: int = 180) -> str:
    """Produce a concise, PII-scrubbed issue summary from the customer's message."""
    if not message or not message.strip():
        return ""
    cleaned = re.sub(r"\s+", " ", message.strip())
    # Scrub emails so unnecessary PII is not passed to voice prompts
    cleaned = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email redacted]", cleaned)
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3].rstrip() + "..."


def build_web_call_dynamic_variables(inquiry_record: dict[str, Any]) -> dict[str, str]:
    """
    Build Retell dynamic variables (priority, customer_name, issue_summary, ticket_id).
    Skips any unavailable field instead of inventing placeholder values.
    """
    variables: dict[str, str] = {}

    raw_priority = (inquiry_record.get("priority") or "").strip().upper()
    if raw_priority:
        variables["priority"] = raw_priority

    raw_name = (inquiry_record.get("customer_name") or "").strip()
    if raw_name and raw_name.lower() != "unknown":
        variables["customer_name"] = raw_name

    issue_summary = summarize_issue(inquiry_record.get("message"))
    if issue_summary:
        variables["issue_summary"] = issue_summary

    ticket_id = inquiry_record.get("id")
    if ticket_id is not None and str(ticket_id).strip():
        variables["ticket_id"] = str(ticket_id)

    return variables


def build_fallback_alert_text(inquiry_record: dict[str, Any]) -> str:
    """Readable fallback text for the dashboard if Retell Web Call is unavailable."""
    vars_dict = build_web_call_dynamic_variables(inquiry_record)
    parts = [
        "Hello, this is the AI notification assistant from AI Solutions Hub.",
    ]
    if "priority" in vars_dict:
        parts.append(f"You have received a new {vars_dict['priority']} support request.")
    else:
        parts.append("You have received a new urgent support request.")

    if "customer_name" in vars_dict:
        parts.append(f"Customer: {vars_dict['customer_name']}.")
    if "issue_summary" in vars_dict:
        parts.append(f"Issue: {vars_dict['issue_summary']}")
    if "ticket_id" in vars_dict:
        parts.append(f"Ticket ID: {vars_dict['ticket_id']}.")
    parts.append("Please review this ticket in your support dashboard and take appropriate action.")
    return " ".join(parts)


def _db_upsert_alert_log(
    supabase_client: Any,
    inquiry_id: Any,
    priority: str,
    issue_summary: str,
    call_status: str,
    retell_call_id: str | None = None,
    last_error: str | None = None,
    increment_attempts: bool = False,
) -> None:
    if supabase_client is None or inquiry_id is None:
        return
    try:
        existing_attempts = 0
        if increment_attempts:
            res = (
                supabase_client.table("retell_call_logs")
                .select("attempts")
                .eq("inquiry_id", inquiry_id)
                .limit(1)
                .execute()
            )
            if res.data and len(res.data) > 0:
                existing_attempts = int(res.data[0].get("attempts") or 0)

        payload: dict[str, Any] = {
            "inquiry_id": inquiry_id,
            "call_type": "web_call",
            "priority": priority,
            "issue_summary": issue_summary,
            "call_status": call_status,
            "retell_call_id": retell_call_id,
            "last_error": (last_error[:500] if last_error else None),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if increment_attempts:
            payload["attempts"] = existing_attempts + 1

        supabase_client.table("retell_call_logs").upsert(
            payload, on_conflict="inquiry_id"
        ).execute()
    except Exception:
        # Optional table may not be migrated yet; never break inquiry flow
        pass


async def register_urgent_alert(
    inquiry_record: dict[str, Any],
    supabase_client: Any = None,
    is_duplicate: bool = False,
) -> dict[str, Any]:
    """
    Register an urgent admin alert for a NEW HIGH/CRITICAL support inquiry.
    Does NOT automatically activate microphone or initiate a Web Call.
    """
    inquiry_type = inquiry_record.get("inquiry_type")
    priority = inquiry_record.get("priority")
    inquiry_id = inquiry_record.get("id")

    if not should_create_urgent_alert(inquiry_type, priority, is_duplicate=is_duplicate):
        return {
            "alert_created": False,
            "status": "skipped",
            "reason": "Not a new HIGH/CRITICAL support inquiry.",
        }

    async with _SESSION_LOCK:
        if inquiry_id is not None and inquiry_id in _ALERT_STORE:
            return {
                "alert_created": False,
                "status": "already_exists",
                "reason": f"Alert already registered for inquiry ID {inquiry_id}.",
            }

        issue_summary = summarize_issue(inquiry_record.get("message"))
        alert_entry = {
            "inquiry_id": inquiry_id,
            "priority": str(priority).lower(),
            "issue_summary": issue_summary,
            "call_status": "pending",
            "retell_call_id": None,
            "created_at": inquiry_record.get("created_at") or datetime.now(timezone.utc).isoformat(),
        }
        if inquiry_id is not None:
            _ALERT_STORE[inquiry_id] = alert_entry

    _db_upsert_alert_log(
        supabase_client,
        inquiry_id=inquiry_id,
        priority=str(priority).lower(),
        issue_summary=issue_summary,
        call_status="pending",
    )

    return {
        "alert_created": True,
        "status": "pending",
        "inquiry_id": inquiry_id,
        "issue_summary": issue_summary,
    }


async def create_retell_web_call_session(
    inquiry_record: dict[str, Any],
    supabase_client: Any = None,
) -> dict[str, Any]:
    """
    Create a Retell Web Call session via POST /v2/create-web-call when the admin
    explicitly clicks 'LISTEN TO AI ALERT'. Returns access_token & call_id only.
    """
    inquiry_id = inquiry_record.get("id")
    priority = (inquiry_record.get("priority") or "").strip().lower()
    inquiry_type = (inquiry_record.get("inquiry_type") or "").strip().lower()

    if inquiry_type != "support" or priority not in ("high", "critical"):
        raise ValueError("Web call alerts are only available for HIGH or CRITICAL support inquiries.")

    api_key = os.getenv("RETELL_API_KEY", "").strip()
    agent_id = os.getenv("RETELL_AGENT_ID", DEFAULT_RETELL_AGENT_ID).strip() or DEFAULT_RETELL_AGENT_ID

    if not api_key:
        raise RuntimeError(
            "Retell AI is not configured. Set RETELL_API_KEY in .env to enable browser Web Calls."
        )

    async with _SESSION_LOCK:
        if inquiry_id is not None and inquiry_id in _ACTIVE_WEB_CALLS:
            raise LookupError(f"A Web Call session is already active for ticket #{inquiry_id}.")
        if inquiry_id is not None:
            _ACTIVE_WEB_CALLS.add(inquiry_id)

    dynamic_vars = build_web_call_dynamic_variables(inquiry_record)
    fallback_text = build_fallback_alert_text(inquiry_record)
    issue_summary = dynamic_vars.get("issue_summary", "")

    payload = {
        "agent_id": agent_id,
        "retell_llm_dynamic_variables": dynamic_vars,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient() as http_client:
            resp = await http_client.post(
                RETELL_CREATE_WEB_CALL_URL,
                json=payload,
                headers=headers,
                timeout=10.0,
            )

        if resp.status_code not in (200, 201):
            err_msg = f"Retell Web Call API rejected request (HTTP {resp.status_code})."
            _db_upsert_alert_log(
                supabase_client,
                inquiry_id=inquiry_id,
                priority=priority,
                issue_summary=issue_summary,
                call_status="failed",
                last_error=err_msg,
                increment_attempts=True,
            )
            async with _SESSION_LOCK:
                _ACTIVE_WEB_CALLS.discard(inquiry_id)
            raise RuntimeError(err_msg)

        data = resp.json() if resp.content else {}
        access_token = data.get("access_token")
        call_id = data.get("call_id")

        if not access_token:
            raise RuntimeError("Retell Web Call API did not return an access_token.")

        if inquiry_id is not None:
            _ALERT_STORE[inquiry_id] = {
                "inquiry_id": inquiry_id,
                "priority": priority,
                "issue_summary": issue_summary,
                "call_status": "connecting",
                "retell_call_id": call_id,
            }

        _db_upsert_alert_log(
            supabase_client,
            inquiry_id=inquiry_id,
            priority=priority,
            issue_summary=issue_summary,
            call_status="connecting",
            retell_call_id=call_id,
            increment_attempts=True,
        )

        return {
            "call_id": call_id,
            "access_token": access_token,
            "agent_id": data.get("agent_id") or agent_id,
            "call_status": data.get("call_status") or "registered",
            "dynamic_variables": dynamic_vars,
            "fallback_text": fallback_text,
        }

    except Exception as exc:
        async with _SESSION_LOCK:
            _ACTIVE_WEB_CALLS.discard(inquiry_id)
        if isinstance(exc, (RuntimeError, ValueError, LookupError)):
            raise
        err_msg = f"Retell Web Call connection error: {type(exc).__name__}"
        _db_upsert_alert_log(
            supabase_client,
            inquiry_id=inquiry_id,
            priority=priority,
            issue_summary=issue_summary,
            call_status="failed",
            last_error=err_msg,
            increment_attempts=True,
        )
        raise RuntimeError(err_msg) from exc


async def update_web_call_status(
    ticket_id: int,
    status: str,
    supabase_client: Any = None,
    retell_call_id: str | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    """Update Web Call lifecycle state ('connecting' | 'connected' | 'ended' | 'failed')."""
    norm_status = status.strip().lower()
    if norm_status not in ("pending", "connecting", "connected", "ended", "failed"):
        raise ValueError("Invalid call status.")

    async with _SESSION_LOCK:
        if norm_status in ("ended", "failed"):
            _ACTIVE_WEB_CALLS.discard(ticket_id)
        if ticket_id in _ALERT_STORE:
            _ALERT_STORE[ticket_id]["call_status"] = norm_status
            if retell_call_id:
                _ALERT_STORE[ticket_id]["retell_call_id"] = retell_call_id

    if supabase_client is not None:
        try:
            update_payload: dict[str, Any] = {
                "call_status": norm_status,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            if retell_call_id:
                update_payload["retell_call_id"] = retell_call_id
            if error_message:
                update_payload["last_error"] = error_message[:500]
            supabase_client.table("retell_call_logs").update(update_payload).eq(
                "inquiry_id", ticket_id
            ).execute()
        except Exception:
            pass

    return {"ticket_id": ticket_id, "call_status": norm_status}


def get_in_memory_alert_state(inquiry_id: Any) -> dict[str, Any] | None:
    """Return cached in-memory alert state for an inquiry ID."""
    return _ALERT_STORE.get(inquiry_id)
