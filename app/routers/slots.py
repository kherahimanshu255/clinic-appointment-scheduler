import csv
import io
from datetime import date, time, datetime, timedelta, timezone
from typing import List
from urllib.parse import quote

from fastapi import APIRouter, Request, Form, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, Appointment, AuditLog
from app.auth import get_current_user, require_front_desk

router = APIRouter(prefix="/slots")
templates = Jinja2Templates(directory="app/templates")

CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))
MAX_BULK_DAYS = 366
MIN_DURATION_MINS = 1
MAX_DURATION_MINS = 480

VISIT_TYPE_DEFAULTS = {
    "Follow-Up Visit": 15,
    "Initial Consultation": 30,
    "Physical Therapy Session": 45,
    "Dental Procedure": 60,
}

CLINIC_ROOMS = [
    "Exam Room 1",
    "Exam Room 2",
    "PT Rehab Bay A",
    "Dental Suite 1",
    "X-Ray & Diagnostics",
]


def time_to_minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def is_in_past(slot_date: date, start_t: time) -> bool:
    """Returns True if (slot_date, start_t) is at or before the current clinic clock (IST)."""
    now_clinic = datetime.now(CLINIC_TZ)
    today_clinic = now_clinic.date()
    if slot_date < today_clinic:
        return True
    if slot_date == today_clinic and start_t <= now_clinic.time():
        return True
    return False


def validate_slot_inputs(
    date_str: str,
    time_str: str,
    duration_mins: int,
) -> tuple[date, time]:
    """Parses ISO date/time safely and validates duration bounds."""
    if not isinstance(duration_mins, int) or duration_mins < MIN_DURATION_MINS or duration_mins > MAX_DURATION_MINS:
        raise ValueError(f"Duration must be between {MIN_DURATION_MINS} and {MAX_DURATION_MINS} minutes.")
    parsed_date = date.fromisoformat(date_str)
    parsed_time = time.fromisoformat(time_str)
    return parsed_date, parsed_time


def _sanitize_csv_cell(value: object) -> object:
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def has_time_collision(
    db: Session,
    provider_id: int,
    slot_date: date,
    start_t: time,
    duration_mins: int,
    exclude_id: int | None = None,
) -> Appointment | None:
    """Returns the first colliding active slot/appointment for this provider & date, or None."""
    new_start = time_to_minutes(start_t)
    new_end = new_start + duration_mins

    query = db.query(Appointment).filter(
        Appointment.provider_id == provider_id,
        Appointment.slot_date == slot_date,
        Appointment.is_archived == False,
        Appointment.status != "cancelled",
    )
    if exclude_id is not None:
        query = query.filter(Appointment.id != exclude_id)

    for existing in query.all():
        ex_start = time_to_minutes(existing.start_time)
        ex_end = ex_start + existing.duration_mins
        if ex_start < new_end and ex_end > new_start:
            return existing
    return None


def has_room_collision(
    db: Session,
    room_name: str | None,
    slot_date: date,
    start_t: time,
    duration_mins: int,
    exclude_id: int | None = None,
) -> Appointment | None:
    """Returns the first colliding active slot/appointment using the same room/equipment, or None."""
    if not room_name or not room_name.strip():
        return None

    clean_room = room_name.strip()
    new_start = time_to_minutes(start_t)
    new_end = new_start + duration_mins

    query = db.query(Appointment).filter(
        Appointment.room_name == clean_room,
        Appointment.slot_date == slot_date,
        Appointment.is_archived == False,
        Appointment.status != "cancelled",
    )
    if exclude_id is not None:
        query = query.filter(Appointment.id != exclude_id)

    for existing in query.all():
        ex_start = time_to_minutes(existing.start_time)
        ex_end = ex_start + existing.duration_mins
        if ex_start < new_end and ex_end > new_start:
            return existing
    return None


@router.get("", response_class=HTMLResponse)
def slots_page(
    request: Request,
    show_archived: bool = Query(False),
    show_past: bool = Query(False),
    filter_date: str | None = Query(None),
    prefill_date: str | None = Query(None),
    prefill_provider: str | None = Query(None),
    msg: str | None = Query(None),
    err: str | None = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    providers = db.query(User).filter(User.role == "provider").order_by(User.name).all()
    today_clinic = datetime.now(CLINIC_TZ).date()

    default_create_date = today_clinic.isoformat()
    if prefill_date:
        try:
            parsed_prefill = date.fromisoformat(prefill_date)
            if parsed_prefill >= today_clinic:
                default_create_date = parsed_prefill.isoformat()
        except ValueError:
            pass

    default_create_provider = (
        int(prefill_provider) if (prefill_provider and prefill_provider.isdigit()) else None
    )

    query = db.query(Appointment)
    if user.role == "provider":
        query = query.filter(Appointment.provider_id == user.id)

    if not show_archived:
        query = query.filter(Appointment.is_archived == False)

    if filter_date:
        try:
            parsed_date = date.fromisoformat(filter_date)
            query = query.filter(Appointment.slot_date == parsed_date)
        except ValueError:
            pass
    elif not show_past:
        query = query.filter(Appointment.slot_date >= today_clinic)

    slots = query.order_by(Appointment.slot_date.asc(), Appointment.start_time.asc()).all()

    return templates.TemplateResponse(
        request,
        "slots.html",
        {
            "user": user,
            "providers": providers,
            "slots": slots,
            "visit_types": VISIT_TYPE_DEFAULTS,
            "rooms": CLINIC_ROOMS,
            "show_archived": show_archived,
            "show_past": show_past,
            "filter_date": filter_date or "",
            "today_str": today_clinic.isoformat(),
            "default_create_date": default_create_date,
            "default_create_provider": default_create_provider,
            "msg": msg,
            "err": err,
            "bulk_report": None,
        },
    )


@router.post("/create")
def create_single_slot(
    provider_id: int = Form(...),
    slot_date: str = Form(...),
    start_time: str = Form(...),
    visit_type: str = Form("Initial Consultation"),
    room_name: str = Form(""),
    duration_mins: int | None = Form(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role == "provider" and provider_id != user.id:
        raise HTTPException(status_code=403, detail="Providers can only create slots for themselves.")

    target_provider = db.query(User).filter(User.id == provider_id, User.role == "provider").first()
    if not target_provider:
        return RedirectResponse(url="/slots?err=" + quote("Invalid provider selected."), status_code=303)

    clean_type = visit_type.strip() or "Initial Consultation"
    clean_room = room_name.strip() or None
    effective_duration = (
        duration_mins if duration_mins is not None else VISIT_TYPE_DEFAULTS.get(clean_type, 30)
    )

    try:
        parsed_date, parsed_time = validate_slot_inputs(slot_date, start_time, effective_duration)
    except ValueError as exc:
        return RedirectResponse(url="/slots?err=" + quote(str(exc) or "Invalid slot input."), status_code=303)

    if is_in_past(parsed_date, parsed_time):
        return RedirectResponse(
            url="/slots?err=" + quote("Cannot create an availability slot in the past (date and time must be in the future)."),
            status_code=303,
        )

    provider_conflict = has_time_collision(db, provider_id, parsed_date, parsed_time, effective_duration)
    if provider_conflict:
        err_text = (
            f"Provider Collision: {target_provider.name} already has a slot at "
            f"{provider_conflict.start_time.strftime('%H:%M')} ({provider_conflict.duration_mins}m) on {parsed_date}."
        )
        return RedirectResponse(url="/slots?err=" + quote(err_text), status_code=303)

    room_conflict = has_room_collision(db, clean_room, parsed_date, parsed_time, effective_duration)
    if room_conflict:
        holder = room_conflict.provider.name if room_conflict.provider else "another provider"
        err_text = (
            f"Room Collision: {clean_room} is already booked by {holder} at "
            f"{room_conflict.start_time.strftime('%H:%M')} ({room_conflict.duration_mins}m) on {parsed_date}."
        )
        return RedirectResponse(url="/slots?err=" + quote(err_text), status_code=303)

    new_slot = Appointment(
        provider_id=provider_id,
        slot_date=parsed_date,
        start_time=parsed_time,
        visit_type=clean_type,
        room_name=clean_room,
        duration_mins=effective_duration,
        status="open",
        is_archived=False,
    )
    db.add(new_slot)
    db.commit()

    return RedirectResponse(url="/slots?msg=" + quote("Availability slot created."), status_code=303)


@router.post("/{slot_id}/edit")
def edit_slot(
    slot_id: int,
    slot_date: str = Form(...),
    start_time: str = Form(...),
    visit_type: str = Form("Initial Consultation"),
    room_name: str = Form(""),
    duration_mins: int = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    slot = db.query(Appointment).filter(Appointment.id == slot_id).first()
    if not slot:
        raise HTTPException(status_code=404, detail="Slot not found.")

    if user.role == "provider" and slot.provider_id != user.id:
        raise HTTPException(status_code=403, detail="Cannot edit another provider's slot.")

    if slot.is_archived:
        return RedirectResponse(
            url="/slots?err=" + quote("Archived slots cannot be edited. Restore the slot first."),
            status_code=303,
        )

    if slot.status != "open":
        return RedirectResponse(
            url="/slots?err=" + quote("Only unbooked (open) slots can be edited."),
            status_code=303,
        )

    try:
        parsed_date, parsed_time = validate_slot_inputs(slot_date, start_time, duration_mins)
    except ValueError as exc:
        return RedirectResponse(url="/slots?err=" + quote(str(exc) or "Invalid slot input."), status_code=303)

    clean_room = room_name.strip() or None

    if is_in_past(parsed_date, parsed_time):
        return RedirectResponse(
            url="/slots?err=" + quote("Cannot move an availability slot into the past."),
            status_code=303,
        )

    provider_conflict = has_time_collision(
        db, slot.provider_id, parsed_date, parsed_time, duration_mins, exclude_id=slot.id
    )
    if provider_conflict:
        return RedirectResponse(
            url="/slots?err=" + quote(f"Cannot update: collides with provider slot at {provider_conflict.start_time.strftime('%H:%M')}."),
            status_code=303,
        )

    room_conflict = has_room_collision(
        db, clean_room, parsed_date, parsed_time, duration_mins, exclude_id=slot.id
    )
    if room_conflict:
        holder = room_conflict.provider.name if room_conflict.provider else "another provider"
        return RedirectResponse(
            url="/slots?err=" + quote(f"Cannot update: {clean_room} is booked by {holder} at {room_conflict.start_time.strftime('%H:%M')}."),
            status_code=303,
        )

    slot.slot_date = parsed_date
    slot.start_time = parsed_time
    slot.visit_type = visit_type.strip() or "Initial Consultation"
    slot.room_name = clean_room
    slot.duration_mins = duration_mins
    db.commit()

    return RedirectResponse(url="/slots?msg=" + quote("Slot updated."), status_code=303)


@router.post("/{slot_id}/archive")
def toggle_archive_slot(
    slot_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    slot = db.query(Appointment).filter(Appointment.id == slot_id).first()
    if not slot:
        raise HTTPException(status_code=404, detail="Slot not found.")

    if user.role == "provider" and slot.provider_id != user.id:
        raise HTTPException(status_code=403, detail="Cannot archive/restore another provider's slot.")

    if slot.is_archived:
        provider_conflict = has_time_collision(
            db, slot.provider_id, slot.slot_date, slot.start_time, slot.duration_mins, exclude_id=slot.id
        )
        if provider_conflict:
            err = (
                f"Cannot restore: collides with active provider appointment at "
                f"{provider_conflict.start_time.strftime('%H:%M')} on {slot.slot_date}."
            )
            return RedirectResponse(url="/slots?err=" + quote(err), status_code=303)

        room_conflict = has_room_collision(
            db, slot.room_name, slot.slot_date, slot.start_time, slot.duration_mins, exclude_id=slot.id
        )
        if room_conflict:
            holder = room_conflict.provider.name if room_conflict.provider else "another provider"
            err = (
                f"Cannot restore: {slot.room_name} is occupied by {holder} at "
                f"{room_conflict.start_time.strftime('%H:%M')} on {slot.slot_date}."
            )
            return RedirectResponse(url="/slots?err=" + quote(err), status_code=303)

    slot.is_archived = not slot.is_archived
    action = "archived" if slot.is_archived else "restored"

    if slot.status != "open" or slot.patient_name or slot.audit_logs:
        db.add(
            AuditLog(
                appointment_id=slot.id,
                actor_id=user.id,
                event_type=f"slot_{action}",
                old_value="active" if slot.is_archived else "archived",
                new_value="archived" if slot.is_archived else "active",
                details=f"Record {action} by {user.name}",
            )
        )

    db.commit()
    return RedirectResponse(url="/slots?msg=" + quote(f"Slot {action}."), status_code=303)


@router.post("/bulk-generate", response_class=HTMLResponse)
def bulk_generate_slots(
    request: Request,
    provider_id: int = Form(...),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weekdays: List[int] = Form(default=[]),
    window_start: str = Form(...),
    window_end: str = Form(...),
    visit_type: str = Form("Initial Consultation"),
    room_name: str = Form(""),
    duration_mins: int | None = Form(None),
    user: User = Depends(require_front_desk),
    db: Session = Depends(get_db),
):
    providers = db.query(User).filter(User.role == "provider").order_by(User.name).all()
    target_provider = db.query(User).filter(User.id == provider_id, User.role == "provider").first()
    today_clinic = datetime.now(CLINIC_TZ).date()

    clean_type = visit_type.strip() or "Initial Consultation"
    clean_room = room_name.strip() or None
    effective_duration = (
        duration_mins if duration_mins is not None else VISIT_TYPE_DEFAULTS.get(clean_type, 30)
    )

    created_items = []
    skipped_items = []
    input_valid = True
    err_msg = None

    try:
        d_start, t_start = validate_slot_inputs(start_date, window_start, effective_duration)
        d_end, t_end = validate_slot_inputs(end_date, window_end, effective_duration)
    except ValueError as exc:
        input_valid = False
        err_msg = str(exc) or "Invalid date, time, or duration."
        d_start = d_end = today_clinic
        t_start = t_end = time(9, 0)

    if input_valid and (d_end - d_start).days > MAX_BULK_DAYS:
        input_valid = False
        err_msg = f"Date range cannot exceed {MAX_BULK_DAYS} days."

    if input_valid and (
        not target_provider
        or d_end < d_start
        or time_to_minutes(t_end) <= time_to_minutes(t_start)
        or not weekdays
    ):
        input_valid = False
        err_msg = "Invalid bulk parameters: check provider, date range, weekdays, and time window."

    if not input_valid:
        slots = (
            db.query(Appointment)
            .filter(Appointment.is_archived == False, Appointment.slot_date >= today_clinic)
            .order_by(Appointment.slot_date.asc(), Appointment.start_time.asc())
            .all()
        )
        return templates.TemplateResponse(
            request,
            "slots.html",
            {
                "user": user,
                "providers": providers,
                "slots": slots,
                "visit_types": VISIT_TYPE_DEFAULTS,
                "rooms": CLINIC_ROOMS,
                "show_archived": False,
                "show_past": False,
                "filter_date": "",
                "today_str": today_clinic.isoformat(),
                "default_create_date": today_clinic.isoformat(),
                "default_create_provider": None,
                "msg": None,
                "err": err_msg,
                "bulk_report": None,
            },
        )

    current_day = d_start
    end_mins = time_to_minutes(t_end)

    while current_day <= d_end:
        if current_day.weekday() in weekdays:
            cursor_mins = time_to_minutes(t_start)
            while cursor_mins + effective_duration <= end_mins:
                slot_t = time(hour=cursor_mins // 60, minute=cursor_mins % 60)
                room_tag = f" · {clean_room}" if clean_room else ""
                label = (
                    f"{current_day.isoformat()} at {slot_t.strftime('%H:%M')} · "
                    f"{clean_type}{room_tag} ({effective_duration}m)"
                )
                if is_in_past(current_day, slot_t):
                    skipped_items.append(f"{label} — slot time has already passed")
                else:
                    provider_conflict = has_time_collision(
                        db, provider_id, current_day, slot_t, effective_duration
                    )
                    room_conflict = has_room_collision(
                        db, clean_room, current_day, slot_t, effective_duration
                    )
                    if provider_conflict:
                        skipped_items.append(
                            f"{label} — provider collided with {provider_conflict.status} slot at "
                            f"{provider_conflict.start_time.strftime('%H:%M')}"
                        )
                    elif room_conflict:
                        holder = room_conflict.provider.name if room_conflict.provider else "another provider"
                        skipped_items.append(
                            f"{label} — room {clean_room} in use by {holder} at "
                            f"{room_conflict.start_time.strftime('%H:%M')}"
                        )
                    else:
                        new_slot = Appointment(
                            provider_id=provider_id,
                            slot_date=current_day,
                            start_time=slot_t,
                            visit_type=clean_type,
                            room_name=clean_room,
                            duration_mins=effective_duration,
                            status="open",
                            is_archived=False,
                        )
                        db.add(new_slot)
                        created_items.append(label)
                cursor_mins += effective_duration
        current_day += timedelta(days=1)

    db.commit()

    slots = (
        db.query(Appointment)
        .filter(Appointment.is_archived == False, Appointment.slot_date >= today_clinic)
        .order_by(Appointment.slot_date.asc(), Appointment.start_time.asc())
        .all()
    )
    bulk_report = {
        "provider_name": target_provider.name,
        "created": created_items,
        "skipped": skipped_items,
    }

    return templates.TemplateResponse(
        request,
        "slots.html",
        {
            "user": user,
            "providers": providers,
            "slots": slots,
            "visit_types": VISIT_TYPE_DEFAULTS,
            "rooms": CLINIC_ROOMS,
            "show_archived": False,
            "show_past": False,
            "filter_date": "",
            "today_str": today_clinic.isoformat(),
            "default_create_date": today_clinic.isoformat(),
            "default_create_provider": None,
            "msg": f"Bulk generation complete: {len(created_items)} created, {len(skipped_items)} skipped.",
            "err": None,
            "bulk_report": bulk_report,
        },
    )


@router.get("/export-csv")
def export_day_schedule_csv(
    export_date: str = Query(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        parsed_date = date.fromisoformat(export_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    query = db.query(Appointment).filter(
        Appointment.slot_date == parsed_date,
        Appointment.is_archived == False,
    )
    if user.role == "provider":
        query = query.filter(
            or_(
                Appointment.provider_id == user.id,
                Appointment.supporting_providers.any(User.id == user.id),
            )
        )

    rows = query.order_by(Appointment.start_time.asc(), Appointment.provider_id.asc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Slot ID",
            "Date",
            "Start Time",
            "Visit Type",
            "Room / Equipment",
            "Duration (mins)",
            "Provider",
            "Status",
            "Patient Name",
            "Patient Contact",
            "Cancel Reason",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                _sanitize_csv_cell(v)
                for v in [
                    r.id,
                    r.slot_date.isoformat(),
                    r.start_time.strftime("%H:%M"),
                    r.visit_type or "Initial Consultation",
                    r.room_name or "Unassigned",
                    r.duration_mins,
                    r.provider.name if r.provider else "",
                    r.status,
                    r.patient_name or "",
                    r.patient_contact or "",
                    r.cancel_reason or "",
                ]
            ]
        )

    output.seek(0)
    filename = f"schedule_{parsed_date.isoformat()}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/day-sheet", response_class=HTMLResponse)
def printable_day_sheet(
    request: Request,
    sheet_date: str = Query(default=""),
    provider_id: str = Query(default=""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now_clinic = datetime.now(CLINIC_TZ)
    try:
        parsed_date = date.fromisoformat(sheet_date) if sheet_date else now_clinic.date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    providers = db.query(User).filter(User.role == "provider").order_by(User.name).all()

    query = db.query(Appointment).filter(
        Appointment.slot_date == parsed_date,
        Appointment.is_archived == False,
    )
    if user.role == "provider":
        query = query.filter(
            or_(
                Appointment.provider_id == user.id,
                Appointment.supporting_providers.any(User.id == user.id),
            )
        )
    elif provider_id.isdigit():
        query = query.filter(Appointment.provider_id == int(provider_id))

    rows = query.order_by(Appointment.start_time.asc(), Appointment.provider_id.asc()).all()

    return templates.TemplateResponse(
        request,
        "day_sheet.html",
        {
            "user": user,
            "providers": providers,
            "selected_provider_id": provider_id,
            "sheet_date": parsed_date.isoformat(),
            "rows": rows,
            "generated_at": now_clinic.strftime("%Y-%m-%d %H:%M IST"),
        },
    )