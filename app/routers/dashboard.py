from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request, Depends, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_, and_
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import User, Appointment
from app.auth import get_current_user

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))


def _scope_query(query, user: User):
    """Apply role-based visibility: front-desk sees all; providers see primary + supporting."""
    if user.role == "provider":
        return query.filter(
            or_(
                Appointment.provider_id == user.id,
                Appointment.supporting_providers.any(User.id == user.id),
            )
        )
    return query


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_view(
    request: Request,
    msg: str | None = Query(None),
    err: str | None = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now_clinic = datetime.now(CLINIC_TZ)
    today_clinic = now_clinic.date()
    current_time_clinic = now_clinic.time()
    current_monday = today_clinic - timedelta(days=today_clinic.weekday())

    # 1. Today's active (non-archived) records
    today_q = (
        db.query(Appointment)
        .options(joinedload(Appointment.provider), joinedload(Appointment.supporting_providers))
        .filter(
            Appointment.slot_date == today_clinic,
            Appointment.is_archived == False,
        )
    )
    today_records = _scope_query(today_q, user).all()
    all_non_open_today = [a for a in today_records if a.status != "open"]
    booked_today = [a for a in all_non_open_today if a.status != "cancelled"]

    # Goal 8 Headline KPI 1 & 2: Appointments Today (excl. cancelled) & Patients Checked In Right Now
    appointments_today_count = len(booked_today)
    checked_in_now_count = sum(1 for a in booked_today if a.status == "checked_in")

    # Goal 8 Headline KPI 3: No-Shows This Week (Mon -> Today)
    no_shows_week_q = db.query(Appointment).filter(
        Appointment.is_archived == False,
        Appointment.status == "no_show",
        Appointment.slot_date >= current_monday,
        Appointment.slot_date <= today_clinic,
    )
    no_shows_this_week_count = _scope_query(no_shows_week_q, user).count()

    # Goal 8 Headline KPI 4: Confirmed Appointments Upcoming (from now onward)
    confirmed_upcoming_q = db.query(Appointment).filter(
        Appointment.is_archived == False,
        Appointment.status == "confirmed",
        or_(
            Appointment.slot_date > today_clinic,
            and_(
                Appointment.slot_date == today_clinic,
                Appointment.start_time >= current_time_clinic,
            ),
        ),
    )
    confirmed_upcoming_count = _scope_query(confirmed_upcoming_q, user).count()

    # Breakdown by status (today's non-open appointments, including cancelled)
    status_order = ["requested", "confirmed", "checked_in", "completed", "no_show", "cancelled"]
    status_counts = {st: 0 for st in status_order}
    for a in all_non_open_today:
        if a.status in status_counts:
            status_counts[a.status] += 1

    # Breakdown by primary provider (today's active non-cancelled appointments)
    provider_stats = defaultdict(
        lambda: {"name": "", "total": 0, "completed": 0, "unconfirmed": 0, "no_show": 0}
    )
    for a in booked_today:
        p_id = a.provider_id
        provider_stats[p_id]["name"] = a.provider.name if a.provider else f"Provider #{p_id}"
        provider_stats[p_id]["total"] += 1
        if a.status == "completed":
            provider_stats[p_id]["completed"] += 1
        elif a.status == "requested":
            provider_stats[p_id]["unconfirmed"] += 1
        elif a.status == "no_show":
            provider_stats[p_id]["no_show"] += 1

    provider_breakdown = sorted(provider_stats.values(), key=lambda x: x["total"], reverse=True)

    # 2. Goal 10: Unconfirmed ('requested') appointments within 24h (dismissible) & <=1h / overdue (stays visible)
    horizon_24h = now_clinic + timedelta(hours=24)
    candidate_q = (
        db.query(Appointment)
        .options(joinedload(Appointment.provider), joinedload(Appointment.supporting_providers))
        .filter(
            Appointment.status == "requested",
            Appointment.is_archived == False,
            Appointment.slot_date <= horizon_24h.date(),
        )
    )
    candidates = (
        _scope_query(candidate_q, user)
        .order_by(Appointment.slot_date.asc(), Appointment.start_time.asc())
        .all()
    )

    urgent_1h = []
    upcoming_24h = []

    for appt in candidates:
        appt_dt = datetime.combine(appt.slot_date, appt.start_time, tzinfo=CLINIC_TZ)
        delta = appt_dt - now_clinic
        mins_away = int(delta.total_seconds() // 60)

        if mins_away <= 60:
            # Remains visible if overdue or within 1 hour, and reappears even if previously dismissed
            urgent_1h.append(
                {
                    "appt": appt,
                    "mins_away": mins_away,
                    "overdue": mins_away < 0,
                    "reappeared": appt.alert_dismissed_at is not None,
                }
            )
        elif 60 < mins_away <= 24 * 60:
            # Hidden if front-desk already dismissed the 24h alert
            if appt.alert_dismissed_at is None:
                hours_away = round(mins_away / 60, 1)
                upcoming_24h.append({"appt": appt, "hours_away": hours_away})

    active_alert_count = len(urgent_1h) + len(upcoming_24h)

    # 3. Goal 8: No-Show Rate across the last 8 weeks (Mon-Sun weeks)
    first_monday = current_monday - timedelta(weeks=7)

    history_q = db.query(Appointment).filter(
        Appointment.is_archived == False,
        Appointment.slot_date >= first_monday,
        Appointment.slot_date <= today_clinic,
        Appointment.status.in_(["completed", "no_show"]),
    )
    history_records = _scope_query(history_q, user).all()

    week_buckets = {}
    for w in range(8):
        w_start = first_monday + timedelta(weeks=w)
        week_buckets[w_start] = {"label": w_start.strftime("%b %d"), "completed": 0, "no_show": 0}

    for a in history_records:
        w_start = a.slot_date - timedelta(days=a.slot_date.weekday())
        if w_start in week_buckets:
            if a.status == "completed":
                week_buckets[w_start]["completed"] += 1
            elif a.status == "no_show":
                week_buckets[w_start]["no_show"] += 1

    chart_labels = []
    chart_rates = []
    chart_counts = []
    for w_start in sorted(week_buckets.keys()):
        b = week_buckets[w_start]
        denom = b["completed"] + b["no_show"]
        rate = round((b["no_show"] / denom) * 100, 1) if denom > 0 else 0.0
        chart_labels.append(b["label"])
        chart_rates.append(rate)
        chart_counts.append(f"{b['no_show']}/{denom}")

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "user": user,
            "msg": msg,
            "err": err,
            "today_str": today_clinic.isoformat(),
            "now_str": now_clinic.strftime("%H:%M IST"),
            "total_booked_today": appointments_today_count,
            "checked_in_now_count": checked_in_now_count,
            "no_shows_this_week_count": no_shows_this_week_count,
            "confirmed_upcoming_count": confirmed_upcoming_count,
            "status_counts": status_counts,
            "provider_breakdown": provider_breakdown,
            "urgent_1h": urgent_1h,
            "upcoming_24h": upcoming_24h,
            "active_alert_count": active_alert_count,
            "chart_labels": chart_labels,
            "chart_rates": chart_rates,
            "chart_counts": chart_counts,
        },
    )