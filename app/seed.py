from datetime import datetime, date, time, timedelta, timezone
from app.database import SessionLocal, engine, Base
from app.models import User, Appointment, VisitNote, AuditLog, WaitlistEntry
from app.auth import hash_password

CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))


def _ensure_dynamic_alerts(db, desk: User, sharma: User, nair: User, now_clinic: datetime):
    """
    Ensures at least one active <1h urgent requested appointment and one active 1h-24h
    requested appointment exist relative to the current clock on boot, without duplicating
    them on rapid restarts.
    """
    requested_rows = (
        db.query(Appointment)
        .filter(
            Appointment.status == "requested",
            Appointment.is_archived == False,
        )
        .all()
    )

    has_urgent_1h = False
    has_upcoming_24h = False

    for appt in requested_rows:
        appt_dt = datetime.combine(appt.slot_date, appt.start_time, tzinfo=CLINIC_TZ)
        delta = appt_dt - now_clinic
        if timedelta(minutes=0) <= delta <= timedelta(hours=1):
            has_urgent_1h = True
        elif timedelta(hours=1) < delta <= timedelta(hours=24):
            has_upcoming_24h = True

    created_any = False

    if not has_urgent_1h:
        urgent_dt = now_clinic + timedelta(minutes=40)
        urgent_appt = Appointment(
            provider_id=sharma.id,
            slot_date=urgent_dt.date(),
            start_time=time(urgent_dt.hour, urgent_dt.minute),
            visit_type="Physical Therapy Session",
            room_name="PT Rehab Bay A",
            duration_mins=45,
            status="requested",
            patient_name="Tushar Deshmukh",
            patient_contact="+91-9899001122",
        )
        db.add(urgent_appt)
        db.flush()
        db.add(
            AuditLog(
                appointment_id=urgent_appt.id,
                actor_id=desk.id,
                event_type="status_change",
                old_value="open",
                new_value="requested",
                details="Urgent walk-in request awaiting confirmation (< 1h window)",
            )
        )
        created_any = True

    if not has_upcoming_24h:
        upcoming_dt = now_clinic + timedelta(hours=6)
        upcoming_appt = Appointment(
            provider_id=nair.id,
            slot_date=upcoming_dt.date(),
            start_time=time(upcoming_dt.hour, 0),
            visit_type="Dental Procedure",
            room_name="Dental Suite 1",
            duration_mins=60,
            status="requested",
            patient_name="Ishita Chatterjee",
            patient_contact="+91-9877665544",
        )
        db.add(upcoming_appt)
        db.flush()
        db.add(
            AuditLog(
                appointment_id=upcoming_appt.id,
                actor_id=desk.id,
                event_type="status_change",
                old_value="open",
                new_value="requested",
                details="Upcoming 24h appointment awaiting confirmation call",
            )
        )
        created_any = True

    if created_any:
        db.commit()


def seed_demo_data():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # 1. Ensure default users exist
        desk = db.query(User).filter(User.email == "desk@clinic.com").first()
        if not desk:
            desk = User(
                name="Priya Verma",
                email="desk@clinic.com",
                password_hash=hash_password("demo1234"),
                role="front_desk",
            )
            db.add(desk)

        sharma = db.query(User).filter(User.email == "dr.sharma@clinic.com").first()
        if not sharma:
            sharma = User(
                name="Dr. Arjun Sharma",
                email="dr.sharma@clinic.com",
                password_hash=hash_password("demo1234"),
                role="provider",
                specialty="Physical Therapy",
            )
            db.add(sharma)

        nair = db.query(User).filter(User.email == "dr.nair@clinic.com").first()
        if not nair:
            nair = User(
                name="Dr. Meera Nair",
                email="dr.nair@clinic.com",
                password_hash=hash_password("demo1234"),
                role="provider",
                specialty="Dentistry",
            )
            db.add(nair)

        db.commit()
        db.refresh(desk)
        db.refresh(sharma)
        db.refresh(nair)

        now_clinic = datetime.now(CLINIC_TZ)
        today = now_clinic.date()

        # Always keep dynamic <1h and 24h demo alerts fresh on startup
        _ensure_dynamic_alerts(db, desk, sharma, nair, now_clinic)

        # Avoid duplicate historical seeding if seed marker patient already exists
        if db.query(Appointment).filter(Appointment.patient_name == "Aarav Kulkarni (Demo)").first():
            print("Historical demo data already seeded; verified dynamic 1h/24h alerts.")
            return

        # 2. Seed 8 weeks of historical completed & no_show visits for the Goal 8 trend chart
        weekly_patterns = [
            (7, 8, 2),   # 20.0%
            (6, 9, 1),   # 10.0%
            (5, 7, 3),   # 30.0%
            (4, 10, 2),  # 16.7%
            (3, 11, 1),  # 8.3%
            (2, 9, 2),   # 18.2%
            (1, 12, 1),  # 7.7%
        ]

        sample_patients = [
            "Rohan Mehta", "Ananya Singh", "Vikram Malhotra", "Sneha Kapoor",
            "Kabir Joshi", "Neha Agarwal", "Siddharth Rao", "Pooja Bansal",
            "Aditya Verma", "Kavita Menon", "Rahul Saxena", "Divya Bhatia",
        ]

        idx = 0
        for weeks_ago, comp_cnt, ns_cnt in weekly_patterns:
            target_monday = (today - timedelta(days=today.weekday())) - timedelta(weeks=weeks_ago)
            for i in range(comp_cnt):
                d = target_monday + timedelta(days=(i % 5))
                t = time(hour=9 + (i % 6), minute=0)
                prov = sharma if i % 2 == 0 else nair
                p_name = sample_patients[idx % len(sample_patients)]
                idx += 1
                db.add(
                    Appointment(
                        provider_id=prov.id,
                        slot_date=d,
                        start_time=t,
                        visit_type="Physical Therapy Session" if prov == sharma else "Dental Procedure",
                        room_name="PT Rehab Bay A" if prov == sharma else "Dental Suite 1",
                        duration_mins=45 if prov == sharma else 60,
                        status="completed",
                        patient_name=p_name,
                        patient_contact=f"+91-98100{10000 + idx}",
                    )
                )

            for j in range(ns_cnt):
                d = target_monday + timedelta(days=((j + 2) % 5))
                t = time(hour=14 + (j % 3), minute=30)
                prov = nair if j % 2 == 0 else sharma
                p_name = sample_patients[idx % len(sample_patients)]
                idx += 1
                db.add(
                    Appointment(
                        provider_id=prov.id,
                        slot_date=d,
                        start_time=t,
                        visit_type="Follow-Up Visit",
                        room_name="Exam Room 1",
                        duration_mins=15,
                        status="no_show",
                        patient_name=p_name,
                        patient_contact=f"+91-98200{10000 + idx}",
                    )
                )

        # 3. Seed Today's Rich Operational Schedule (Multi-status + Care Team + Notes + Audit Trail)
        today_completed = Appointment(
            provider_id=sharma.id,
            slot_date=today,
            start_time=time(9, 0),
            visit_type="Physical Therapy Session",
            room_name="PT Rehab Bay A",
            duration_mins=45,
            status="completed",
            patient_name="Aarav Kulkarni (Demo)",
            patient_contact="+91-9811122233",
        )
        today_completed.supporting_providers.append(nair)
        db.add(today_completed)
        db.flush()

        db.add(
            VisitNote(
                appointment_id=today_completed.id,
                author_id=sharma.id,
                content="Initial lumbar mobility assessment complete. Recommended 2-week physiotherapy protocol.",
            )
        )
        db.add(
            VisitNote(
                appointment_id=today_completed.id,
                author_id=nair.id,
                content="Reviewed TMJ alignment alongside cervical posture; cleared for combined rehab.",
            )
        )
        db.add_all([
            AuditLog(appointment_id=today_completed.id, actor_id=desk.id, event_type="status_change", old_value="open", new_value="requested", details="Booked for Aarav Kulkarni (Demo)"),
            AuditLog(appointment_id=today_completed.id, actor_id=desk.id, event_type="status_change", old_value="requested", new_value="confirmed"),
            AuditLog(appointment_id=today_completed.id, actor_id=sharma.id, event_type="care_team_added", new_value=nair.name, details=f"Added {nair.name} as supporting provider"),
            AuditLog(appointment_id=today_completed.id, actor_id=desk.id, event_type="status_change", old_value="confirmed", new_value="checked_in"),
            AuditLog(appointment_id=today_completed.id, actor_id=sharma.id, event_type="status_change", old_value="checked_in", new_value="completed"),
        ])

        today_checked_in = Appointment(
            provider_id=nair.id,
            slot_date=today,
            start_time=time(10, 30),
            visit_type="Dental Procedure",
            room_name="Dental Suite 1",
            duration_mins=60,
            status="checked_in",
            patient_name="Meenakshi Iyer",
            patient_contact="+91-9811144455",
        )
        db.add(today_checked_in)
        db.flush()
        db.add_all([
            AuditLog(appointment_id=today_checked_in.id, actor_id=desk.id, event_type="status_change", old_value="open", new_value="requested"),
            AuditLog(appointment_id=today_checked_in.id, actor_id=desk.id, event_type="status_change", old_value="requested", new_value="confirmed"),
            AuditLog(appointment_id=today_checked_in.id, actor_id=desk.id, event_type="status_change", old_value="confirmed", new_value="checked_in"),
        ])

        # 4. Open future slots & initial waitlist entry ready for reviewer testing
        tomorrow = today + timedelta(days=1)
        for h in [11, 15, 16]:
            db.add(
                Appointment(
                    provider_id=sharma.id,
                    slot_date=tomorrow,
                    start_time=time(h, 0),
                    visit_type="Physical Therapy Session",
                    room_name="PT Rehab Bay A",
                    duration_mins=45,
                    status="open",
                )
            )
            db.add(
                Appointment(
                    provider_id=nair.id,
                    slot_date=tomorrow,
                    start_time=time(h, 0),
                    visit_type="Initial Consultation",
                    room_name="Exam Room 1",
                    duration_mins=30,
                    status="open",
                )
            )

        db.add(
            WaitlistEntry(
                patient_name="Karan Malhotra",
                patient_contact="+91-9811998877",
                preferred_date=tomorrow,
                provider_id=sharma.id,
                visit_type="Physical Therapy Session",
                notes="Prefers morning PT slot if any cancellation opens up",
                status="waiting",
            )
        )

        db.commit()
        print("Successfully seeded 8-week history, today's visits, dynamic 1h/24h alerts, open slots, and waitlist!")
    finally:
        db.close()


if __name__ == "__main__":
    seed_demo_data()