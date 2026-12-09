from fastapi import FastAPI, Depends
from fastapi.responses import RedirectResponse
from sqlalchemy import text

from app.database import engine, Base
from app.models import User
from app.auth import get_current_user_optional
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

app.include_router(auth_routes.router)
app.include_router(slots.router)
app.include_router(appointments.router)
app.include_router(dashboard.router)

# Idempotently populate demo accounts, 8-week history, and alert scenarios on boot
seed_demo_data()


@app.get("/")
def root(user: User | None = Depends(get_current_user_optional)):
    return RedirectResponse(url="/dashboard" if user else "/login", status_code=303)