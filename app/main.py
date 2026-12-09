from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, Depends, Request
from fastapi.responses import RedirectResponse, HTMLResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy import text, or_

from app.database import engine, Base, SessionLocal
from app.models import User, Appointment
from app.auth import get_current_user_optional, serializer, COOKIE_NAME
from app.routers import auth_routes, slots, appointments, dashboard
from app.seed import seed_demo_data

Base.metadata.create_all(bind=engine)

# Safe idempotent column checks for existing PostgreSQL deployments
with engine.begin() as conn:
    conn.execute(
        text("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS alert_dismissed_at TIMESTAMPTZ")
    )
    conn.execute(
        text("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS visit_type VARCHAR(60)")
    )
    conn.execute(
        text("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS room_name VARCHAR(60)")
    )

app = FastAPI(title="Clinic Appointment Scheduler")

CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))


@app.middleware("http")
async def inject_nav_alert_count(request: Request, call_next):
    request.state.active_alert_count = 0
    token = request.cookies.get(COOKIE_NAME)
    if token:
        db = SessionLocal()
        try:
            data = serializer.loads(token, max_age=60 * 60 * 24 * 7)
            user = db.query(User).filter(User.id == data.get("user_id")).first()
            if user:
                now_clinic = datetime.now(CLINIC_TZ)
                horizon_24h = now_clinic + timedelta(hours=24)
                q = db.query(Appointment).filter(
                    Appointment.status == "requested",
                    Appointment.is_archived == False,
                    Appointment.slot_date <= horizon_24h.date(),
                )
                if user.role == "provider":
                    q = q.filter(
                        or_(
                            Appointment.provider_id == user.id,
                            Appointment.supporting_providers.any(User.id == user.id),
                        )
                    )
                count = 0
                for appt in q.all():
                    appt_dt = datetime.combine(appt.slot_date, appt.start_time, tzinfo=CLINIC_TZ)
                    mins_away = int((appt_dt - now_clinic).total_seconds() // 60)
                    if mins_away <= 60 or (60 < mins_away <= 24 * 60 and appt.alert_dismissed_at is None):
                        count += 1
                request.state.active_alert_count = count
        except Exception:
            pass
        finally:
            db.close()

    return await call_next(request)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code in (302, 303, 307):
        location = exc.headers.get("Location", "/login") if exc.headers else "/login"
        return RedirectResponse(url=location, status_code=exc.status_code)

    if exc.status_code in (403, 404):
        body = f"""
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>{exc.status_code} — ClinicFlow</title>
            <script src="https://cdn.tailwindcss.com"></script>
        </head>
        <body class="bg-slate-50 text-slate-800 min-h-screen flex items-center justify-center p-4">
            <div class="bg-white border border-slate-200 rounded-xl shadow-sm p-8 max-w-md w-full text-center">
                <p class="text-xs font-bold uppercase tracking-wider text-rose-600 mb-1">HTTP {exc.status_code}</p>
                <h1 class="text-xl font-bold text-slate-900 mb-2">
                    {"Access Denied" if exc.status_code == 403 else "Page Not Found"}
                </h1>
                <p class="text-sm text-slate-600 mb-6">{exc.detail}</p>
                <a href="/dashboard" class="inline-block bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold px-4 py-2 rounded-lg">
                    Return to Dashboard
                </a>
            </div>
        </body>
        </html>
        """
        return HTMLResponse(content=body, status_code=exc.status_code)

    return HTMLResponse(content=str(exc.detail), status_code=exc.status_code)


app.include_router(auth_routes.router)
app.include_router(slots.router)
app.include_router(appointments.router)
app.include_router(dashboard.router)

# Idempotently populate demo accounts, 8-week history, and alert scenarios on boot
seed_demo_data()


@app.get("/")
def root(user: User | None = Depends(get_current_user_optional)):
    return RedirectResponse(url="/dashboard" if user else "/login", status_code=303)