from fastapi import FastAPI, Depends
from fastapi.responses import RedirectResponse

from app.database import engine, Base
from app.models import User
from app.auth import get_current_user_optional
from app.routers import auth_routes, slots, appointments, dashboard
from app.seed import seed_demo_data

Base.metadata.create_all(bind=engine)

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