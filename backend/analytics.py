"""
AI Solutions Hub - Admin Analytics Router
Provides authenticated, timezone-aware (Asia/Karachi, UTC+5), deduplicated
analytics endpoints backed by Supabase customer_inquiries.
"""

from __future__ import annotations

import hmac
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query

try:
    from zoneinfo import ZoneInfo

    PK_TZ = ZoneInfo("Asia/Karachi")
except Exception:  # pragma: no cover - fallback when tzdata is absent on Windows
    PK_TZ = timezone(timedelta(hours=5), name="PKT")


router = APIRouter(prefix="/analytics", tags=["Analytics"])

# Bound at startup from main.py (or mocked in tests)
_supabase_client: Any = None


def set_supabase_client(client: Any) -> None:
    """Bind the shared Supabase client instance for analytics queries."""
    global _supabase_client
    _supabase_client = client


def _get_supabase() -> Any:
    if _supabase_client is None:
        raise HTTPException(
            status_code=503,
            detail="Database client is not initialized.",
        )
    return _supabase_client


# --------------------------------------------------
# AUTHENTICATION (FAIL-CLOSED)
# --------------------------------------------------

def verify_admin_access(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> bool:
    """
    Restrict analytics endpoints to authorized administrators.
    Reads ADMIN_API_KEY from environment; fails closed if unconfigured.
    """
    expected_key = os.getenv("ADMIN_API_KEY", "").strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail=(
                "Admin authentication is not configured. "
                "Set ADMIN_API_KEY in .env to access analytics."
            ),
        )

    provided_key = (x_admin_key or "").strip()
    if not provided_key and authorization:
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            provided_key = parts[1].strip()

    if not provided_key or not hmac.compare_digest(provided_key, expected_key):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: invalid or missing admin API key.",
        )

    return True


# --------------------------------------------------
# DATE RANGE & TIMEZONE HELPERS (Asia/Karachi UTC+5)
# --------------------------------------------------

DatePreset = Literal[
    "today",
    "7d",
    "30d",
    "90d",
    "this_month",
    "this_year",
    "6m",
    "12m",
    "custom",
]

_ANALYTICS_COLUMNS = (
    "id, customer_name, email, message, inquiry_type, priority, "
    "customer_intent, product, requires_human, status, created_at"
)


def resolve_date_range(
    range_preset: DatePreset = "7d",
    start_date: str | None = None,
    end_date: str | None = None,
    now_utc: datetime | None = None,
) -> tuple[datetime, datetime, datetime, datetime, str]:
    """
    Resolve a date preset or custom YYYY-MM-DD range in Asia/Karachi (PKT)
    and convert boundaries to UTC for PostgreSQL/Supabase queries.

    Returns:
        (start_utc, end_utc, start_pkt, end_pkt, label)
    """
    current_utc = now_utc or datetime.now(timezone.utc)
    now_pkt = current_utc.astimezone(PK_TZ)
    today_start_pkt = now_pkt.replace(hour=0, minute=0, second=0, microsecond=0)

    if range_preset == "custom":
        if not start_date or not end_date:
            raise HTTPException(
                status_code=400,
                detail="Both start_date and end_date (YYYY-MM-DD) are required for custom range.",
            )
        try:
            s_d = date.fromisoformat(start_date.strip())
            e_d = date.fromisoformat(end_date.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid date format. Expected YYYY-MM-DD.",
            ) from exc

        if s_d > e_d:
            raise HTTPException(
                status_code=400,
                detail="start_date must be on or before end_date.",
            )
        if (e_d - s_d).days > 730:
            raise HTTPException(
                status_code=400,
                detail="Custom date range cannot exceed 730 days.",
            )

        start_pkt = datetime(s_d.year, s_d.month, s_d.day, 0, 0, 0, tzinfo=PK_TZ)
        end_pkt = datetime(e_d.year, e_d.month, e_d.day, 23, 59, 59, 999999, tzinfo=PK_TZ)
        label = f"{s_d.isoformat()} to {e_d.isoformat()}"
    elif range_preset == "today":
        start_pkt = today_start_pkt
        end_pkt = now_pkt
        label = "Today"
    elif range_preset == "7d":
        start_pkt = today_start_pkt - timedelta(days=6)
        end_pkt = now_pkt
        label = "Last 7 days"
    elif range_preset == "30d":
        start_pkt = today_start_pkt - timedelta(days=29)
        end_pkt = now_pkt
        label = "Last 30 days"
    elif range_preset == "90d":
        start_pkt = today_start_pkt - timedelta(days=89)
        end_pkt = now_pkt
        label = "Last 90 days"
    elif range_preset == "this_month":
        start_pkt = today_start_pkt.replace(day=1)
        end_pkt = now_pkt
        label = "This month"
    elif range_preset == "this_year":
        start_pkt = today_start_pkt.replace(month=1, day=1)
        end_pkt = now_pkt
        label = "This year"
    elif range_preset == "6m":
        start_pkt = today_start_pkt - timedelta(days=182)
        end_pkt = now_pkt
        label = "Last 6 months"
    elif range_preset == "12m":
        start_pkt = today_start_pkt - timedelta(days=364)
        end_pkt = now_pkt
        label = "Last 12 months"
    else:  # pragma: no cover
        raise HTTPException(status_code=400, detail="Unsupported date range preset.")

    return (
        start_pkt.astimezone(timezone.utc),
        end_pkt.astimezone(timezone.utc),
        start_pkt,
        end_pkt,
        label,
    )


def _parse_created_at_pkt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(PK_TZ)
    except Exception:
        return None


# --------------------------------------------------
# DATA FETCH & DEDUPLICATION
# --------------------------------------------------

def _fetch_inquiries_in_range(start_utc: datetime, end_utc: datetime) -> list[dict[str, Any]]:
    """
    Fetch inquiry records from Supabase within [start_utc, end_utc]
    selecting only required analytics columns.
    """
    sb = _get_supabase()
    try:
        res = (
            sb.table("customer_inquiries")
            .select(_ANALYTICS_COLUMNS)
            .gte("created_at", start_utc.isoformat())
            .lte("created_at", end_utc.isoformat())
            .order("created_at", desc=False)
            .execute()
        )
        return list(res.data or [])
    except HTTPException:
        raise
    except Exception as exc:
        print("ANALYTICS DB ERROR:", repr(exc))
        raise HTTPException(
            status_code=503,
            detail="Failed to query analytics data from Supabase.",
        ) from exc


def deduplicate_inquiries(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """
    Exclude duplicate submissions (same normalized email + normalized message),
    keeping the earliest record.

    Returns:
        (unique_rows, duplicates_excluded_count)
    """
    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []

    for row in rows:
        email_norm = (row.get("email") or "").strip().lower()
        msg_norm = re.sub(r"\s+", " ", (row.get("message") or "").strip().lower())
        dedup_key = (email_norm, msg_norm)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        unique.append(row)

    return unique, len(rows) - len(unique)


def _is_demo_request(row: dict[str, Any]) -> bool:
    intent = (row.get("customer_intent") or "").strip().lower()
    msg = (row.get("message") or "").strip().lower()
    return (
        intent == "wants_product_demo"
        or "demo" in intent
        or msg.startswith("[demo request]")
    )


def _safe_norm(value: Any, default: str) -> str:
    if value is None:
        return default
    s = str(value).strip().lower()
    return s if s else default


# --------------------------------------------------
# ANALYTICS ENDPOINTS
# --------------------------------------------------

@router.get("/overview")
async def get_analytics_overview(
    range: DatePreset = Query(default="7d"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    _authorized: bool = Depends(verify_admin_access),
):
    """Return KPI overview cards for the selected date range (PKT)."""
    start_utc, end_utc, start_pkt, end_pkt, label = resolve_date_range(
        range_preset=range,
        start_date=start_date,
        end_date=end_date,
    )

    raw_rows = _fetch_inquiries_in_range(start_utc, end_utc)
    unique_rows, duplicates_excluded = deduplicate_inquiries(raw_rows)

    # Previous period of equal duration
    period_span = end_utc - start_utc
    prev_end_utc = start_utc - timedelta(microseconds=1)
    prev_start_utc = prev_end_utc - period_span
    prev_raw = _fetch_inquiries_in_range(prev_start_utc, prev_end_utc)
    prev_unique, _ = deduplicate_inquiries(prev_raw)

    total_unique = len(unique_rows)
    prev_total = len(prev_unique)

    if prev_total == 0:
        change_pct = 0.0 if total_unique == 0 else None
    else:
        change_pct = round(((total_unique - prev_total) / prev_total) * 100, 1)

    sales_rows = [r for r in unique_rows if _safe_norm(r.get("inquiry_type"), "general") == "sales"]
    support_rows = [r for r in unique_rows if _safe_norm(r.get("inquiry_type"), "general") == "support"]
    general_rows = [r for r in unique_rows if _safe_norm(r.get("inquiry_type"), "general") == "general"]
    demo_rows = [r for r in unique_rows if _is_demo_request(r)]

    # Support ticket status breakdown
    support_open = 0
    support_pending = 0
    support_resolved = 0
    support_high = 0
    support_normal = 0
    support_critical = 0

    for r in support_rows:
        st = _safe_norm(r.get("status"), "received")
        if st in ("resolved", "closed"):
            support_resolved += 1
        elif st in ("received", "pending"):
            support_pending += 1
            support_open += 1
        else:
            support_open += 1

        pr = _safe_norm(r.get("priority"), "medium")
        if pr == "critical":
            support_critical += 1
            support_high += 1
        elif pr == "high":
            support_high += 1
        else:
            support_normal += 1

    # Demo request breakdown
    demo_pending = sum(
        1 for r in demo_rows if _safe_norm(r.get("status"), "received") in ("received", "pending")
    )
    demo_confirmed = sum(
        1 for r in demo_rows if _safe_norm(r.get("status"), "received") == "confirmed"
    )
    demo_completed = sum(
        1 for r in demo_rows if _safe_norm(r.get("status"), "received") == "completed"
    )

    # Conversion rate: only computed if actual converted status records exist
    converted_sales = sum(
        1 for r in sales_rows if _safe_norm(r.get("status"), "received") == "converted"
    )
    has_conversion_tracking = any(
        _safe_norm(r.get("status"), "received") in ("converted", "won", "closed_won")
        for r in unique_rows
    )
    conversion_rate: float | None = None
    if has_conversion_tracking and len(sales_rows) > 0:
        conversion_rate = round((converted_sales / len(sales_rows)) * 100, 1)

    return {
        "timezone": "Asia/Karachi",
        "range": {
            "preset": range,
            "label": label,
            "start_pkt": start_pkt.isoformat(),
            "end_pkt": end_pkt.isoformat(),
        },
        "total_inquiries": {
            "total_unique": total_unique,
            "previous_unique": prev_total,
            "change_pct": change_pct,
            "raw_total": len(raw_rows),
            "duplicates_excluded": duplicates_excluded,
        },
        "sales_leads": {
            "total": len(sales_rows),
            "qualified": None,
            "hot": None,
            "warm": None,
            "cold": None,
            "scoring_available": False,
            "note": "Lead qualification and hot/warm/cold scoring are not yet tracked in customer_inquiries.",
        },
        "support_tickets": {
            "total": len(support_rows),
            "open": support_open,
            "pending": support_pending,
            "resolved": support_resolved,
        },
        "demo_requests": {
            "total": len(demo_rows),
            "pending": demo_pending,
            "confirmed": demo_confirmed if demo_confirmed > 0 else None,
            "completed": demo_completed if demo_completed > 0 else None,
            "booking_integration_configured": False,
            "note": "Calendar booking integration is not configured; demo requests are tracked as pending leads.",
        },
        "conversion_rate": {
            "rate": conversion_rate,
            "converted_leads": converted_sales if has_conversion_tracking else None,
            "eligible_leads": len(sales_rows),
            "available": has_conversion_tracking,
            "note": (
                "Computed from converted sales leads."
                if has_conversion_tracking
                else "Not available — purchase/converted status is not tracked in customer_inquiries."
            ),
        },
        "support_priority": {
            "urgent_high": support_high,
            "normal": support_normal,
            "critical": support_critical if support_critical > 0 else None,
            "critical_available": support_critical > 0,
        },
        "general_inquiries": len(general_rows),
    }


@router.get("/trends")
async def get_analytics_trends(
    granularity: Literal["daily", "weekly", "monthly"] = Query(default="daily"),
    range: DatePreset = Query(default="7d"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    _authorized: bool = Depends(verify_admin_access),
):
    """Return daily, weekly, or monthly inquiry trends in Asia/Karachi time."""
    start_utc, end_utc, start_pkt, end_pkt, label = resolve_date_range(
        range_preset=range,
        start_date=start_date,
        end_date=end_date,
    )

    raw_rows = _fetch_inquiries_in_range(start_utc, end_utc)
    unique_rows, _ = deduplicate_inquiries(raw_rows)

    buckets: dict[str, dict[str, int]] = defaultdict(
        lambda: {"sales": 0, "support": 0, "general": 0, "total": 0}
    )

    # Pre-populate continuous buckets so zero-activity days/weeks/months render cleanly
    ordered_keys: list[str] = []
    if granularity == "daily":
        cursor = start_pkt.date()
        end_d = end_pkt.date()
        while cursor <= end_d:
            key = cursor.isoformat()
            ordered_keys.append(key)
            _ = buckets[key]
            cursor += timedelta(days=1)
    elif granularity == "weekly":
        cursor = start_pkt.date() - timedelta(days=start_pkt.date().weekday())
        end_d = end_pkt.date()
        while cursor <= end_d:
            key = cursor.isoformat()
            ordered_keys.append(key)
            _ = buckets[key]
            cursor += timedelta(days=7)
    else:  # monthly
        y, m = start_pkt.year, start_pkt.month
        end_y, end_m = end_pkt.year, end_pkt.month
        while (y, m) <= (end_y, end_m):
            key = f"{y:04d}-{m:02d}"
            ordered_keys.append(key)
            _ = buckets[key]
            m += 1
            if m > 12:
                m = 1
                y += 1

    for row in unique_rows:
        dt_pkt = _parse_created_at_pkt(row.get("created_at"))
        if dt_pkt is None:
            continue
        if granularity == "daily":
            key = dt_pkt.date().isoformat()
        elif granularity == "weekly":
            week_start = dt_pkt.date() - timedelta(days=dt_pkt.date().weekday())
            key = week_start.isoformat()
        else:
            key = f"{dt_pkt.year:04d}-{dt_pkt.month:02d}"

        if key not in buckets:
            ordered_keys.append(key)

        itype = _safe_norm(row.get("inquiry_type"), "general")
        if itype not in ("sales", "support", "general"):
            itype = "general"
        buckets[key][itype] += 1
        buckets[key]["total"] += 1

    series = [
        {
            "period": key,
            "sales": buckets[key]["sales"],
            "support": buckets[key]["support"],
            "general": buckets[key]["general"],
            "total": buckets[key]["total"],
        }
        for key in ordered_keys
    ]

    return {
        "timezone": "Asia/Karachi",
        "granularity": granularity,
        "range": {"preset": range, "label": label},
        "series": series,
    }


@router.get("/distribution")
async def get_analytics_distribution(
    range: DatePreset = Query(default="7d"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    _authorized: bool = Depends(verify_admin_access),
):
    """Return inquiry type, support priority, and product distributions."""
    start_utc, end_utc, _, _, label = resolve_date_range(
        range_preset=range,
        start_date=start_date,
        end_date=end_date,
    )

    raw_rows = _fetch_inquiries_in_range(start_utc, end_utc)
    unique_rows, _ = deduplicate_inquiries(raw_rows)

    type_counts = {"sales": 0, "support": 0, "general": 0}
    support_priority_counts = {"high": 0, "medium": 0, "low": 0, "critical": 0}
    product_counts: dict[str, int] = defaultdict(int)

    for row in unique_rows:
        itype = _safe_norm(row.get("inquiry_type"), "general")
        if itype not in type_counts:
            itype = "general"
        type_counts[itype] += 1

        if itype == "support":
            pr = _safe_norm(row.get("priority"), "medium")
            if pr not in support_priority_counts:
                pr = "medium"
            support_priority_counts[pr] += 1

        prod = (row.get("product") or "").strip() or "Unspecified"
        product_counts[prod] += 1

    return {
        "timezone": "Asia/Karachi",
        "range": {"preset": range, "label": label},
        "total_unique": len(unique_rows),
        "inquiry_type_distribution": type_counts,
        "support_priority_distribution": {
            "urgent_high": support_priority_counts["high"],
            "normal_medium": support_priority_counts["medium"],
            "low": support_priority_counts["low"],
            "critical": support_priority_counts["critical"],
        },
        "product_distribution": dict(
            sorted(product_counts.items(), key=lambda kv: kv[1], reverse=True)
        ),
    }


@router.get("/demo-requests")
async def get_demo_request_analytics(
    range: DatePreset = Query(default="7d"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    _authorized: bool = Depends(verify_admin_access),
):
    """Return demo request counts, status breakdown, and product interest."""
    start_utc, end_utc, _, _, label = resolve_date_range(
        range_preset=range,
        start_date=start_date,
        end_date=end_date,
    )

    raw_rows = _fetch_inquiries_in_range(start_utc, end_utc)
    unique_rows, _ = deduplicate_inquiries(raw_rows)
    demo_rows = [r for r in unique_rows if _is_demo_request(r)]

    status_counts: dict[str, int] = defaultdict(int)
    product_counts: dict[str, int] = defaultdict(int)

    for row in demo_rows:
        st = _safe_norm(row.get("status"), "received")
        status_counts[st] += 1
        prod = (row.get("product") or "").strip() or "Unspecified"
        product_counts[prod] += 1

    return {
        "timezone": "Asia/Karachi",
        "range": {"preset": range, "label": label},
        "total": len(demo_rows),
        "pending": status_counts.get("received", 0) + status_counts.get("pending", 0),
        "confirmed": status_counts.get("confirmed", 0),
        "completed": status_counts.get("completed", 0),
        "status_breakdown": dict(status_counts),
        "by_product": dict(
            sorted(product_counts.items(), key=lambda kv: kv[1], reverse=True)
        ),
        "booking_integration_configured": False,
        "note": "Demo requests are routed to Monday.com Sales CRM as pending requests; no automated calendar booking is connected.",
    }


# --------------------------------------------------
# URGENT SUPPORT ALERTS & RETELL WEB CALL ENDPOINTS
# --------------------------------------------------

def _get_retell_helpers():
    try:
        from backend import retell_notifier
    except ImportError:
        import retell_notifier
    return retell_notifier


@router.get("/urgent-alerts")
async def get_urgent_support_alerts(
    range: DatePreset = Query(default="30d"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    _authorized: bool = Depends(verify_admin_access),
):
    """
    Return deduplicated HIGH and CRITICAL support inquiries for the Admin
    Dashboard 'URGENT SUPPORT ALERTS' panel.
    """
    start_utc, end_utc, _, _, label = resolve_date_range(
        range_preset=range,
        start_date=start_date,
        end_date=end_date,
    )

    raw_rows = _fetch_inquiries_in_range(start_utc, end_utc)
    unique_rows, _ = deduplicate_inquiries(raw_rows)

    urgent_rows = [
        r for r in unique_rows
        if _safe_norm(r.get("inquiry_type"), "general") == "support"
        and _safe_norm(r.get("priority"), "medium") in ("high", "critical")
    ]
    urgent_rows.sort(key=lambda r: r.get("id") or 0, reverse=True)

    retell = _get_retell_helpers()
    sb = _get_supabase()

    # Fetch call logs if retell_call_logs table exists
    logs_by_id: dict[Any, dict[str, Any]] = {}
    if urgent_rows:
        try:
            ids = [r["id"] for r in urgent_rows if r.get("id") is not None]
            if ids:
                log_res = (
                    sb.table("retell_call_logs")
                    .select("inquiry_id, retell_call_id, call_status, issue_summary, last_error")
                    .in_("inquiry_id", ids)
                    .execute()
                )
                for lg in (log_res.data or []):
                    logs_by_id[lg.get("inquiry_id")] = lg
        except Exception:
            pass

    alerts = []
    for row in urgent_rows:
        tid = row.get("id")
        db_log = logs_by_id.get(tid, {})
        mem_log = retell.get_in_memory_alert_state(tid) or {}

        call_status = mem_log.get("call_status") or db_log.get("call_status") or "pending"
        retell_call_id = mem_log.get("retell_call_id") or db_log.get("retell_call_id")
        issue_summary = (
            db_log.get("issue_summary")
            or mem_log.get("issue_summary")
            or retell.summarize_issue(row.get("message"))
        )

        raw_name = (row.get("customer_name") or "").strip()
        alerts.append({
            "ticket_id": tid,
            "priority": _safe_norm(row.get("priority"), "high").upper(),
            "customer_name": raw_name if raw_name else "Unknown",
            "customer_email": row.get("email") or "Not provided",
            "issue_summary": issue_summary,
            "message": row.get("message") or "",
            "product": row.get("product") or "Unspecified",
            "created_at": row.get("created_at"),
            "call_status": call_status,
            "retell_call_id": retell_call_id,
            "fallback_text": retell.build_fallback_alert_text(row),
        })

    return {
        "timezone": "Asia/Karachi",
        "range": {"preset": range, "label": label},
        "total": len(alerts),
        "alerts": alerts,
    }


@router.post("/urgent-alerts/{ticket_id}/web-call")
async def start_urgent_alert_web_call(
    ticket_id: int,
    _authorized: bool = Depends(verify_admin_access),
):
    """
    Create an authenticated Retell Web Call session for a specific HIGH/CRITICAL
    support ticket when the administrator clicks 'LISTEN TO AI ALERT'.
    """
    if ticket_id <= 0:
        raise HTTPException(status_code=400, detail="Invalid ticket ID.")

    sb = _get_supabase()
    try:
        res = (
            sb.table("customer_inquiries")
            .select(_ANALYTICS_COLUMNS)
            .eq("id", ticket_id)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        print("WEB CALL DB FETCH ERROR:", repr(exc))
        raise HTTPException(status_code=503, detail="Failed to fetch ticket from Supabase.") from exc

    if not res.data:
        raise HTTPException(status_code=404, detail=f"Ticket #{ticket_id} not found.")

    inquiry_row = res.data[0]
    retell = _get_retell_helpers()

    try:
        session = await retell.create_retell_web_call_session(inquiry_row, supabase_client=sb)
        return session
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/urgent-alerts/{ticket_id}/status")
async def update_urgent_alert_call_status(
    ticket_id: int,
    payload: dict[str, Any],
    _authorized: bool = Depends(verify_admin_access),
):
    """Update Web Call lifecycle status from the Admin Dashboard browser SDK."""
    if ticket_id <= 0:
        raise HTTPException(status_code=400, detail="Invalid ticket ID.")

    status_val = str(payload.get("status") or "").strip().lower()
    retell = _get_retell_helpers()
    sb = _get_supabase()

    try:
        return await retell.update_web_call_status(
            ticket_id=ticket_id,
            status=status_val,
            supabase_client=sb,
            retell_call_id=payload.get("retell_call_id"),
            error_message=payload.get("error_message"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
