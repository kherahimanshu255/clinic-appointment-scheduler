import math
from datetime import date, datetime, timezone, timedelta
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request, Form, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_, and_, update
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import User, Appointment, VisitNote, AuditLog, WaitlistEntry
from app.auth import get_current_user, require_front_desk
from app.routers.slots import (
    has_time_collision,
    has_room_collision,
    is_in_past,
    CLINIC_ROOMS,
    VISIT_TYPE_DEFAULTS,
)

router = APIRouter(prefix="/appointments")
templates = Jinja2Templates(directory="app/templates")

CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))

ALLOWED_TRANSITIONS = {
    "requested": ["confirmed", "cancelled"],
    "confirmed": ["checked_in", "cancelled", "no_show"],
    "checked_in": ["completed"],
    "completed": [],
    "no_show": [],
    "cancelled": [],
}


def can_access_appointment(user: User, appt: Appointment) -> bool:
    if user.role == "front_desk":
        return True
    if appt.provider_id == user.id:
        return True
    return any(sp.id == user.id for sp in appt.supporting_providers)


def log_audit(
    db: Session,
    appointment_id: int,
    actor_id: int,
    event_type: str,
    old_value: str | None = None,
    new_value: str | None = None,
    details: str | None = None,
):
    db.add(
        AuditLog(
            appointment_id=appointment_id,
            actor_id=actor_id,
            event_type=event_type,
            old_value=old_value,
            new_value=new_value,
            details=details,
        )
    )


@router.get("", response_class=HTMLResponse)
def list_appointments(
    request: Request,
    q: str = Query(""),
    provider_id: str = Query(""),
    status: str = Query(""),
    date_from: str = Query(""),
    date_to: str = Query(""),
    include_past: bool = Query(False),
    sort_by: str = Query("datetime"),
    sort_dir: str = Query("asc"),
    page: int = Query(1, ge=1),
    msg: str | None = Query(None),
    err: str | None = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    page_size = 10
    providers = db.query(User).filter(User.role == "provider").order_by(User.name).all()

    now_clinic = datetime.now(CLINIC_TZ)
    today_clinic = now_clinic.date()
    current_time_clinic = now_clinic.time()

    query = (
        db.query(Appointment)
        .join(User, Appointment.provider_id == User.id)
        .options(joinedload(Appointment.provider), joinedload(Appointment.supporting_providers))
        .filter(Appointment.is_archived == False)
    )

    if user.role == "provider":
        query = query.filter(
            or_(
                Appointment.provider_id == user.id,
                Appointment.supporting_providers.any(User.id == user.id),
            )
        )

    if q.strip():
        query = query.filter(Appointment.patient_name.ilike(f"%{q.strip()}%"))

    if provider_id.isdigit():
        query = query.filter(Appointment.provider_id == int(provider_id))

    if status.strip():
        query = query.filter(Appointment.status == status.strip())
    else:
        query = query.filter(Appointment.status != "open")

    if date_from:
        try:
            query = query.filter(Appointment.slot_date >= date.fromisoformat(date_from))
        except ValueError:
            pass

    if date_to:
        try:
            query = query.filter(Appointment.slot_date <= date.fromisoformat(date_to))
        except ValueError:
            pass

    has_active_filter = bool(
        q.strip() or provider_id.isdigit() or status.strip() or date_from or date_to
    )
    showing_upcoming_only = not include_past and not has_active_filter
    if showing_upcoming_only:
        query = query.filter(Appointment.slot_date >= today_clinic)

    total_matches = query.distinct().count()
    total_pages = max(1, math.ceil(total_matches / page_size))
    page = min(page, total_pages)

    if sort_by == "status":
        order_cols = [
            Appointment.status.desc() if sort_dir == "desc" else Appointment.status.asc(),
            Appointment.id.asc(),
        ]
    elif sort_by == "provider":
        order_cols = [
            User.name.desc() if sort_dir == "desc" else User.name.asc(),
            Appointment.id.asc(),
        ]
    else:
        if sort_dir == "desc":
            order_cols = [
                Appointment.slot_date.desc(),
                Appointment.start_time.desc(),
                Appointment.id.desc(),
            ]
        else:
            order_cols = [
                Appointment.slot_date.asc(),
                Appointment.start_time.asc(),
                Appointment.id.asc(),
            ]

    appointments = (
        query.order_by(*order_cols)
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    open_slots_q = db.query(Appointment).filter(
        Appointment.status == "open",
        Appointment.is_archived == False,
        or_(
            Appointment.slot_date > today_clinic,
            and_(
                Appointment.slot_date == today_clinic,
                Appointment.start_time > current_time_clinic,
            ),
        ),
    )
    if user.role == "provider":
        open_slots_q = open_slots_q.filter(Appointment.provider_id == user.id)
    open_slots = (
        open_slots_q.order_by(Appointment.slot_date.asc(), Appointment.start_time.asc())
        .limit(100)
        .all()
    )

    waitlist_q = (
        db.query(WaitlistEntry)
        .options(joinedload(WaitlistEntry.provider))
        .filter(WaitlistEntry.status == "waiting")
    )
    if user.role == "provider":
        waitlist_q = waitlist_q.filter(
            or_(WaitlistEntry.provider_id == user.id, WaitlistEntry.provider_id.is_(None))
        )
    waitlist_entries = waitlist_q.order_by(
        WaitlistEntry.preferred_date.asc(), WaitlistEntry.created_at.asc()
    ).all()

    waitlist_rows = []
    unmatched_waitlist_count = 0
    for entry in waitlist_entries:
        matching_slots = [
            s
            for s in open_slots
            if s.slot_date == entry.preferred_date
            and (entry.provider_id is None or s.provider_id == entry.provider_id)
        ]

        freed_cancelled = []
        if entry.preferred_date >= today_clinic:
            cand_q = (
                db.query(Appointment)
                .options(joinedload(Appointment.provider))
                .filter(
                    Appointment.status == "cancelled",
                    Appointment.is_archived == False,
                    Appointment.slot_date == entry.preferred_date,
                )
            )
            if entry.provider_id is not None:
                cand_q = cand_q.filter(Appointment.provider_id == entry.provider_id)
            elif user.role == "provider":
                cand_q = cand_q.filter(Appointment.provider_id == user.id)

            for c_appt in cand_q.order_by(Appointment.start_time.asc()).all():
                if c_appt.slot_date == today_clinic and c_appt.start_time <= current_time_clinic:
                    continue
                if (
                    has_time_collision(
                        db,
                        c_appt.provider_id,
                        c_appt.slot_date,
                        c_appt.start_time,
                        c_appt.duration_mins,
                    )
                    is None
                    and has_room_collision(
                        db,
                        c_appt.room_name,
                        c_appt.slot_date,
                        c_appt.start_time,
                        c_appt.duration_mins,
                    )
                    is None
                ):
                    freed_cancelled.append(c_appt)

        if not matching_slots and not freed_cancelled:
            unmatched_waitlist_count += 1

        waitlist_rows.append(
            {
                "entry": entry,
                "matching_slots": matching_slots,
                "freed_cancelled": freed_cancelled,
            }
        )

    return templates.TemplateResponse(
        request,
        "appointments.html",
        {
            "user": user,
            "providers": providers,
            "appointments": appointments,
            "open_slots": open_slots,
            "waitlist_rows": waitlist_rows,
            "unmatched_waitlist_count": unmatched_waitlist_count,
            "visit_types": VISIT_TYPE_DEFAULTS,
            "today_str": today_clinic.isoformat(),
            "showing_upcoming_only": showing_upcoming_only,
            "include_past": include_past,
            "q": q,
            "provider_id": provider_id,
            "status": status,
            "date_from": date_from,
            "date_to": date_to,
            "sort_by": sort_by,
            "sort_dir": sort_dir,
            "page": page,
            "total_pages": total_pages,
            "total_matches": total_matches,
            "urlencode": urlencode,
            "msg": msg,
            "err": err,
        },
    )


@router.post("/book")
def book_open_slot(
    slot_id: int = Form(...),
    patient_name: str = Form(...),
    patient_contact: str = Form(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clean_name = patient_name.strip()
    if not clean_name:
        return RedirectResponse(
            url="/appointments?err=" + quote("Patient name is required."), status_code=303
        )

    clean_contact = patient_contact.strip() or None

    slot = db.query(Appointment).filter(Appointment.id == slot_id).first()
    if not slot:
        return RedirectResponse(
            url="/appointments?err=" + quote("Slot not found."), status_code=303
        )

    if user.role == "provider" and slot.provider_id != user.id:
        raise HTTPException(status_code=403, detail="Providers can only book their own slots.")

    if is_in_past(slot.slot_date, slot.start_time):
        return RedirectResponse(
            url="/appointments?err=" + quote("Cannot book a slot in the past."), status_code=303
        )

    if slot.is_archived:
        return RedirectResponse(
            url="/appointments?err=" + quote("Slot is archived."), status_code=303
        )

    if slot.status != "open":
        return RedirectResponse(
            url="/appointments?err=" + quote("This slot is already booked."), status_code=303
        )

    updated = (
        db.execute(
            update(Appointment)
            .where(
                Appointment.id == slot_id,
                Appointment.status == "open",
                Appointment.is_archived == False,
            )
            .values(
                patient_name=clean_name,
                patient_contact=clean_contact,
                status="requested",
            )
            .execution_options(synchronize_session=False)
        )
    )

    if updated.rowcount != 1:
        db.rollback()
        return RedirectResponse(
            url="/appointments?err="
            + quote("This slot was just booked or archived by another action. Please pick another open slot."),
            status_code=303,
        )

    log_audit(
        db,
        appointment_id=slot_id,
        actor_id=user.id,
        event_type="status_change",
        old_value="open",
        new_value="requested",
        details=f"Booked for patient {clean_name}",
    )
    db.commit()

    return RedirectResponse(
        url=f"/appointments/{slot_id}?msg=" + quote("Appointment booked in Requested status."),
        status_code=303,
    )


@router.post("/waitlist/add")
def add_waitlist_entry(
    patient_name: str = Form(...),
    patient_contact: str = Form(""),
    preferred_date: str = Form(...),
    provider_id: str = Form(""),
    visit_type: str = Form("Initial Consultation"),
    notes: str = Form(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not patient_name.strip():
        return RedirectResponse(
            url="/appointments?err=" + quote("Patient name is required for waitlist."),
            status_code=303,
        )

    try:
        parsed_date = date.fromisoformat(preferred_date)
    except ValueError:
        return RedirectResponse(
            url="/appointments?err=" + quote("Invalid preferred date."), status_code=303
        )

    today_clinic = datetime.now(CLINIC_TZ).date()
    if parsed_date < today_clinic:
        return RedirectResponse(
            url="/appointments?err=" + quote("Cannot add waitlist entry for a past date."),
            status_code=303,
        )

    target_provider_id = None
    if user.role == "provider":
        target_provider_id = user.id
    elif provider_id.isdigit():
        target_provider_id = int(provider_id)

    entry = WaitlistEntry(
        patient_name=patient_name.strip(),
        patient_contact=patient_contact.strip() or None,
        preferred_date=parsed_date,
        provider_id=target_provider_id,
        visit_type=visit_type.strip() or "Initial Consultation",
        notes=notes.strip() or None,
        status="waiting",
    )
    db.add(entry)
    db.commit()

    return RedirectResponse(
        url="/appointments?msg="
        + quote(f"Added {entry.patient_name} to the waitlist for {parsed_date}."),
        status_code=303,
    )


@router.post("/waitlist/{entry_id}/assign")
def assign_waitlist_to_slot(
    entry_id: int,
    slot_id: int = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entry = db.query(WaitlistEntry).filter(WaitlistEntry.id == entry_id).first()
    if not entry or entry.status != "waiting":
        return RedirectResponse(
            url="/appointments?err=" + quote("Waitlist entry not found or already resolved."),
            status_code=303,
        )

    slot = db.query(Appointment).filter(Appointment.id == slot_id).first()
    if not slot or slot.is_archived or slot.status != "open":
        return RedirectResponse(
            url="/appointments?err=" + quote("Selected slot is no longer open."), status_code=303
        )

    if user.role == "provider" and slot.provider_id != user.id:
        raise HTTPException(
            status_code=403, detail="Providers can only assign waitlist patients to their own slots."
        )

    now_clinic = datetime.now(CLINIC_TZ)
    slot_dt = datetime.combine(slot.slot_date, slot.start_time, tzinfo=CLINIC_TZ)
    if slot_dt <= now_clinic:
        return RedirectResponse(
            url="/appointments?err=" + quote("Cannot assign a waitlist entry to a past slot."),
            status_code=303,
        )

    if slot.slot_date != entry.preferred_date:
        return RedirectResponse(
            url="/appointments?err=" + quote("Slot date does not match waitlist preferred date."),
            status_code=303,
        )

    if entry.provider_id is not None and slot.provider_id != entry.provider_id:
        return RedirectResponse(
            url="/appointments?err=" + quote("Slot provider does not match waitlist preference."),
            status_code=303,
        )

    new_visit_type = entry.visit_type or slot.visit_type
    new_duration = VISIT_TYPE_DEFAULTS.get(new_visit_type, slot.duration_mins)
    if has_time_collision(
        db, slot.provider_id, slot.slot_date, slot.start_time, new_duration, exclude_id=slot.id
    ):
        return RedirectResponse(
            url="/appointments?err=" + quote("Visit duration collides with an adjacent provider slot."),
            status_code=303,
        )
    if has_room_collision(
        db, slot.room_name, slot.slot_date, slot.start_time, new_duration, exclude_id=slot.id
    ):
        return RedirectResponse(
            url="/appointments?err=" + quote("Visit duration collides with an adjacent room booking."),
            status_code=303,
        )

    slot.patient_name = entry.patient_name
    slot.patient_contact = entry.patient_contact
    slot.visit_type = new_visit_type
    slot.duration_mins = new_duration
    slot.status = "requested"

    entry.status = "fulfilled"
    entry.fulfilled_appointment_id = slot.id

    log_audit(
        db,
        appointment_id=slot.id,
        actor_id=user.id,
        event_type="status_change",
        old_value="open",
        new_value="requested",
        details=f"Filled from waitlist (#{entry.id}) for patient {entry.patient_name}",
    )
    db.commit()

    return RedirectResponse(
        url=f"/appointments/{slot.id}?msg="
        + quote(f"Booked waitlisted patient {entry.patient_name} into slot #{slot.id}."),
        status_code=303,
    )


@router.post("/waitlist/{entry_id}/fill-cancelled/{cancelled_appt_id}")
def fill_cancelled_slot_from_waitlist(
    entry_id: int,
    cancelled_appt_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entry = db.query(WaitlistEntry).filter(WaitlistEntry.id == entry_id).first()
    if not entry or entry.status != "waiting":
        return RedirectResponse(
            url="/appointments?err=" + quote("Waitlist entry not found or already resolved."),
            status_code=303,
        )

    cancelled_appt = db.query(Appointment).filter(Appointment.id == cancelled_appt_id).first()
    if not cancelled_appt or cancelled_appt.status != "cancelled":
        return RedirectResponse(
            url="/appointments?err=" + quote("Cancelled appointment reference not found."),
            status_code=303,
        )

    if user.role == "provider" and cancelled_appt.provider_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied.")

    now_clinic = datetime.now(CLINIC_TZ)
    cancelled_dt = datetime.combine(
        cancelled_appt.slot_date, cancelled_appt.start_time, tzinfo=CLINIC_TZ
    )
    if cancelled_dt <= now_clinic:
        return RedirectResponse(
            url=f"/appointments/{cancelled_appt.id}?err="
            + quote("Cannot backfill a past appointment window."),
            status_code=303,
        )

    if cancelled_appt.slot_date != entry.preferred_date:
        return RedirectResponse(
            url=f"/appointments/{cancelled_appt.id}?err="
            + quote("Cancelled appointment date does not match waitlist preferred date."),
            status_code=303,
        )

    if entry.provider_id is not None and cancelled_appt.provider_id != entry.provider_id:
        return RedirectResponse(
            url=f"/appointments/{cancelled_appt.id}?err="
            + quote("Cancelled appointment provider does not match waitlist preference."),
            status_code=303,
        )

    provider_conflict = has_time_collision(
        db,
        cancelled_appt.provider_id,
        cancelled_appt.slot_date,
        cancelled_appt.start_time,
        cancelled_appt.duration_mins,
    )
    if provider_conflict:
        return RedirectResponse(
            url=f"/appointments/{cancelled_appt.id}?err="
            + quote("Cannot fill: that time window was already rebooked."),
            status_code=303,
        )

    room_conflict = has_room_collision(
        db,
        cancelled_appt.room_name,
        cancelled_appt.slot_date,
        cancelled_appt.start_time,
        cancelled_appt.duration_mins,
    )
    if room_conflict:
        return RedirectResponse(
            url=f"/appointments/{cancelled_appt.id}?err="
            + quote(f"Cannot fill: {cancelled_appt.room_name} is now occupied."),
            status_code=303,
        )

    replacement = Appointment(
        provider_id=cancelled_appt.provider_id,
        slot_date=cancelled_appt.slot_date,
        start_time=cancelled_appt.start_time,
        visit_type=entry.visit_type or cancelled_appt.visit_type,
        room_name=cancelled_appt.room_name,
        duration_mins=cancelled_appt.duration_mins,
        patient_name=entry.patient_name,
        patient_contact=entry.patient_contact,
        status="requested",
        is_archived=False,
    )
    db.add(replacement)
    db.flush()

    entry.status = "fulfilled"
    entry.fulfilled_appointment_id = replacement.id

    log_audit(
        db,
        appointment_id=replacement.id,
        actor_id=user.id,
        event_type="status_change",
        old_value="open",
        new_value="requested",
        details=f"Waitlist backfill (#{entry.id}) into freed slot from cancelled appointment #{cancelled_appt.id}",
    )
    db.commit()

    return RedirectResponse(
        url=f"/appointments/{replacement.id}?msg="
        + quote(f"Waitlisted patient {entry.patient_name} scheduled into freed slot!"),
        status_code=303,
    )


@router.post("/waitlist/{entry_id}/remove")
def remove_waitlist_entry(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entry = db.query(WaitlistEntry).filter(WaitlistEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Waitlist entry not found.")

    if user.role == "provider" and entry.provider_id not in (None, user.id):
        raise HTTPException(status_code=403, detail="Access denied.")

    entry.status = "removed"
    db.commit()
    return RedirectResponse(
        url="/appointments?msg=" + quote(f"Removed {entry.patient_name} from waitlist."),
        status_code=303,
    )


@router.get("/{appointment_id}", response_class=HTMLResponse)
def appointment_detail(
    request: Request,
    appointment_id: int,
    msg: str | None = Query(None),
    err: str | None = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    appt = (
        db.query(Appointment)
        .options(
            joinedload(Appointment.provider),
            joinedload(Appointment.supporting_providers),
            joinedload(Appointment.notes).joinedload(VisitNote.author),
            joinedload(Appointment.audit_logs).joinedload(AuditLog.actor),
        )
        .filter(Appointment.id == appointment_id)
        .first()
    )
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    if not can_access_appointment(user, appt):
        raise HTTPException(status_code=403, detail="Access denied to this appointment.")

    all_providers = db.query(User).filter(User.role == "provider").order_by(User.name).all()
    supporting_ids = {sp.id for sp in appt.supporting_providers}
    available_supporting = [
        p for p in all_providers if p.id != appt.provider_id and p.id not in supporting_ids
    ]

    matching_waitlist = []
    if appt.status == "cancelled":
        slot_still_free = (
            has_time_collision(
                db, appt.provider_id, appt.slot_date, appt.start_time, appt.duration_mins
            )
            is None
            and has_room_collision(
                db, appt.room_name, appt.slot_date, appt.start_time, appt.duration_mins
            )
            is None
        )
        if slot_still_free:
            matching_waitlist = (
                db.query(WaitlistEntry)
                .options(joinedload(WaitlistEntry.provider))
                .filter(
                    WaitlistEntry.status == "waiting",
                    WaitlistEntry.preferred_date == appt.slot_date,
                    or_(
                        WaitlistEntry.provider_id == appt.provider_id,
                        WaitlistEntry.provider_id.is_(None),
                    ),
                )
                .order_by(WaitlistEntry.created_at.asc())
                .all()
            )

    return templates.TemplateResponse(
        request,
        "appointment_detail.html",
        {
            "user": user,
            "appt": appt,
            "rooms": CLINIC_ROOMS,
            "all_providers": all_providers,
            "available_supporting": available_supporting,
            "matching_waitlist": matching_waitlist,
            "allowed_next": ALLOWED_TRANSITIONS.get(appt.status, []),
            "msg": msg,
            "err": err,
        },
    )


@router.post("/{appointment_id}/room")
def assign_appointment_room(
    appointment_id: int,
    room_name: str = Form(""),
    user: User = Depends(require_front_desk),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    clean_room = room_name.strip() or None
    if clean_room == appt.room_name:
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err=" + quote("Room assignment is unchanged."),
            status_code=303,
        )

    room_conflict = has_room_collision(
        db,
        clean_room,
        appt.slot_date,
        appt.start_time,
        appt.duration_mins,
        exclude_id=appt.id,
    )
    if room_conflict:
        holder = room_conflict.provider.name if room_conflict.provider else "another provider"
        err = (
            f"Room Collision: {clean_room} is already booked by {holder} at "
            f"{room_conflict.start_time.strftime('%H:%M')}."
        )
        return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)

    old_room = appt.room_name or "Unassigned"
    new_room = clean_room or "Unassigned"
    appt.room_name = clean_room

    log_audit(
        db,
        appointment_id=appt.id,
        actor_id=user.id,
        event_type="room_assigned",
        old_value=old_room,
        new_value=new_room,
        details=f"Room/equipment updated from {old_room} to {new_room}",
    )
    db.commit()
    return RedirectResponse(
        url=f"/appointments/{appt.id}?msg=" + quote(f"Room updated to {new_room}."),
        status_code=303,
    )


@router.post("/{appointment_id}/status")
def update_status(
    appointment_id: int,
    new_status: str = Form(...),
    cancel_reason: str = Form(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    appt = (
        db.query(Appointment)
        .options(joinedload(Appointment.supporting_providers))
        .filter(Appointment.id == appointment_id)
        .first()
    )
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    if not can_access_appointment(user, appt):
        raise HTTPException(status_code=403, detail="Access denied to this appointment.")

    old_status = appt.status
    if old_status == "open":
        err = "Illegal move: an open slot must be booked with a patient first."
        return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)

    allowed = ALLOWED_TRANSITIONS.get(old_status, [])

    if new_status == "cancelled":
        if old_status in ["checked_in", "completed"]:
            err = f"Illegal move: cannot cancel an appointment once it is '{old_status}'."
            return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)
        if old_status not in ["requested", "confirmed"]:
            err = f"Illegal move: cannot cancel from '{old_status}'."
            return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)
        if not cancel_reason.strip():
            err = "Cancellation rejected: a cancellation reason is mandatory."
            return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)

    elif new_status not in allowed:
        err = f"Illegal transition: cannot move from '{old_status}' to '{new_status}'."
        return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)

    if new_status == "no_show":
        scheduled_dt = datetime.combine(appt.slot_date, appt.start_time, tzinfo=CLINIC_TZ)
        now_clinic = datetime.now(CLINIC_TZ)
        if now_clinic <= scheduled_dt:
            err = "Illegal move: cannot mark No Show before the scheduled appointment start time has passed."
            return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)

    appt.status = new_status
    if new_status == "cancelled":
        appt.cancel_reason = cancel_reason.strip()
        log_audit(
            db,
            appointment_id=appt.id,
            actor_id=user.id,
            event_type="cancelled",
            old_value=old_status,
            new_value="cancelled",
            details=f"Reason: {appt.cancel_reason}",
        )
        matching_count = (
            db.query(WaitlistEntry)
            .filter(
                WaitlistEntry.status == "waiting",
                WaitlistEntry.preferred_date == appt.slot_date,
                or_(
                    WaitlistEntry.provider_id == appt.provider_id,
                    WaitlistEntry.provider_id.is_(None),
                ),
            )
            .count()
        )
        db.commit()
        banner = "Appointment cancelled."
        if matching_count > 0:
            banner += (
                f" Waitlist Match: {matching_count} waiting patient(s) match "
                f"{appt.slot_date} — backfill below!"
            )
        return RedirectResponse(
            url=f"/appointments/{appt.id}?msg=" + quote(banner),
            status_code=303,
        )

    log_audit(
        db,
        appointment_id=appt.id,
        actor_id=user.id,
        event_type="status_change",
        old_value=old_status,
        new_value=new_status,
    )
    db.commit()
    return RedirectResponse(
        url=f"/appointments/{appt.id}?msg=" + quote(f"Status updated to '{new_status}'."),
        status_code=303,
    )


@router.post("/{appointment_id}/dismiss-alert")
def dismiss_unconfirmed_alert(
    appointment_id: int,
    user: User = Depends(require_front_desk),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    if appt.status != "requested":
        return RedirectResponse(
            url="/dashboard?err="
            + quote("Only unconfirmed (requested) appointments have active alerts."),
            status_code=303,
        )

    appt.alert_dismissed_at = datetime.now(timezone.utc)
    db.commit()
    return RedirectResponse(
        url="/dashboard?msg="
        + quote(
            f"Alert dismissed for {appt.patient_name}. It will reappear if still unconfirmed 1 hour before start."
        ),
        status_code=303,
    )


@router.post("/{appointment_id}/reassign")
def reassign_primary_provider(
    appointment_id: int,
    new_provider_id: int = Form(...),
    user: User = Depends(require_front_desk),
    db: Session = Depends(get_db),
):
    appt = (
        db.query(Appointment)
        .options(joinedload(Appointment.provider), joinedload(Appointment.supporting_providers))
        .filter(Appointment.id == appointment_id)
        .first()
    )
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    if new_provider_id == appt.provider_id:
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err=" + quote("Already assigned to this provider."),
            status_code=303,
        )

    target = db.query(User).filter(User.id == new_provider_id, User.role == "provider").first()
    if not target:
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err=" + quote("Invalid provider."), status_code=303
        )

    conflict = has_time_collision(
        db,
        new_provider_id,
        appt.slot_date,
        appt.start_time,
        appt.duration_mins,
        exclude_id=appt.id,
    )
    if conflict:
        err = (
            f"Cannot reassign: {target.name} has a conflicting slot at "
            f"{conflict.start_time.strftime('%H:%M')}."
        )
        return RedirectResponse(url=f"/appointments/{appt.id}?err=" + quote(err), status_code=303)

    old_name = appt.provider.name
    removed_supporting = next(
        (sp for sp in appt.supporting_providers if sp.id == new_provider_id), None
    )
    if removed_supporting:
        appt.supporting_providers = [
            sp for sp in appt.supporting_providers if sp.id != new_provider_id
        ]
        log_audit(
            db,
            appointment_id=appt.id,
            actor_id=user.id,
            event_type="care_team_removed",
            old_value=removed_supporting.name,
            details=f"Removed {removed_supporting.name} from supporting care team upon promotion to primary provider",
        )

    appt.provider_id = new_provider_id

    log_audit(
        db,
        appointment_id=appt.id,
        actor_id=user.id,
        event_type="provider_reassigned",
        old_value=old_name,
        new_value=target.name,
        details=f"Reassigned primary provider from {old_name} to {target.name}",
    )
    db.commit()
    return RedirectResponse(
        url=f"/appointments/{appt.id}?msg=" + quote(f"Reassigned to {target.name}."),
        status_code=303,
    )


@router.post("/{appointment_id}/care-team/add")
def add_supporting_provider(
    appointment_id: int,
    supporting_provider_id: int = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    appt = (
        db.query(Appointment)
        .options(joinedload(Appointment.supporting_providers))
        .filter(Appointment.id == appointment_id)
        .first()
    )
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    if user.role != "front_desk" and appt.provider_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="Only front-desk or the primary provider can add supporting providers.",
        )

    if supporting_provider_id == appt.provider_id:
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err="
            + quote("Primary provider is already on this appointment."),
            status_code=303,
        )

    target = (
        db.query(User).filter(User.id == supporting_provider_id, User.role == "provider").first()
    )
    if not target:
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err=" + quote("Invalid provider."), status_code=303
        )

    if any(sp.id == supporting_provider_id for sp in appt.supporting_providers):
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err="
            + quote("Provider is already on the care team."),
            status_code=303,
        )

    appt.supporting_providers.append(target)
    log_audit(
        db,
        appointment_id=appt.id,
        actor_id=user.id,
        event_type="care_team_added",
        new_value=target.name,
        details=f"Added {target.name} as supporting provider",
    )
    db.commit()
    return RedirectResponse(
        url=f"/appointments/{appt.id}?msg=" + quote(f"Added {target.name} to care team."),
        status_code=303,
    )


@router.post("/{appointment_id}/care-team/{provider_id}/remove")
def remove_supporting_provider(
    appointment_id: int,
    provider_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    appt = (
        db.query(Appointment)
        .options(joinedload(Appointment.supporting_providers))
        .filter(Appointment.id == appointment_id)
        .first()
    )
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    if not can_access_appointment(user, appt):
        raise HTTPException(status_code=403, detail="Access denied.")

    if user.role == "provider" and appt.provider_id != user.id and provider_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="Supporting providers can only remove themselves from a care team.",
        )

    target = next((sp for sp in appt.supporting_providers if sp.id == provider_id), None)
    if not target:
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err=" + quote("Provider not in care team."),
            status_code=303,
        )

    appt.supporting_providers = [sp for sp in appt.supporting_providers if sp.id != provider_id]
    log_audit(
        db,
        appointment_id=appt.id,
        actor_id=user.id,
        event_type="care_team_removed",
        old_value=target.name,
        details=f"Removed {target.name} from care team",
    )
    db.commit()
    return RedirectResponse(
        url=f"/appointments/{appt.id}?msg=" + quote(f"Removed {target.name} from care team."),
        status_code=303,
    )


@router.post("/{appointment_id}/notes")
def add_visit_note(
    appointment_id: int,
    content: str = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role != "provider":
        raise HTTPException(status_code=403, detail="Only providers can write visit notes.")

    appt = (
        db.query(Appointment)
        .options(joinedload(Appointment.supporting_providers))
        .filter(Appointment.id == appointment_id)
        .first()
    )
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    if not can_access_appointment(user, appt):
        raise HTTPException(status_code=403, detail="You are not assigned to this appointment.")

    if not content.strip():
        return RedirectResponse(
            url=f"/appointments/{appt.id}?err=" + quote("Visit note cannot be empty."),
            status_code=303,
        )

    note = VisitNote(appointment_id=appt.id, author_id=user.id, content=content.strip())
    db.add(note)

    log_audit(
        db,
        appointment_id=appt.id,
        actor_id=user.id,
        event_type="note_added",
        details=f"Visit note added by {user.name}",
    )
    db.commit()
    return RedirectResponse(
        url=f"/appointments/{appt.id}?msg=" + quote("Visit note added."), status_code=303
    )


@router.post("/{appointment_id}/notes/{note_id}/edit")
def edit_visit_note(
    appointment_id: int,
    note_id: int,
    content: str = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    note = (
        db.query(VisitNote)
        .filter(VisitNote.id == note_id, VisitNote.appointment_id == appointment_id)
        .first()
    )
    if not note:
        raise HTTPException(status_code=404, detail="Visit note not found.")

    if note.author_id != user.id:
        raise HTTPException(
            status_code=403, detail="Only the provider who wrote this note can edit it."
        )

    if not content.strip():
        return RedirectResponse(
            url=f"/appointments/{appointment_id}?err=" + quote("Visit note cannot be empty."),
            status_code=303,
        )

    old_content = note.content
    new_content = content.strip()
    if new_content == old_content:
        return RedirectResponse(
            url=f"/appointments/{appointment_id}?msg=" + quote("No changes made to visit note."),
            status_code=303,
        )

    note.content = new_content
    log_audit(
        db,
        appointment_id=appointment_id,
        actor_id=user.id,
        event_type="note_edited",
        details=f"Visit note #{note.id} edited by {user.name}. Previous text: {old_content}",
    )
    db.commit()
    return RedirectResponse(
        url=f"/appointments/{appointment_id}?msg=" + quote("Visit note updated."), status_code=303
    )