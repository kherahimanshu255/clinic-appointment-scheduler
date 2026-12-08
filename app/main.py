from fastapi import FastAPI, Request, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.database import engine, Base, SessionLocal
from app.models import User
from app.auth import hash_password, get_current_user, get_current_user_optional
from app.routers import auth_routes, slots, appointments

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Clinic Appointment Scheduler")
templates = Jinja2Templates(directory="app/templates")

app.include_router(auth_routes.router)
app.include_router(slots.router)
app.include_router(appointments.router)

def ensure_default_users():
    db = SessionLocal()
    try:
        if not db.query(User).first():
            users = [
                User(name="Priya Verma", email="desk@clinic.com", password_hash=hash_password("demo1234"), role="front_desk"),
                User(name="Dr. Arjun Sharma", email="dr.sharma@clinic.com", password_hash=hash_password("demo1234"), role="provider", specialty="Physical Therapy"),
                User(name="Dr. Meera Nair", email="dr.nair@clinic.com", password_hash=hash_password("demo1234"), role="provider", specialty="Dentistry"),
            ]
            db.add_all(users)
            db.commit()
    finally:
        db.close()

ensure_default_users()

@app.get("/")
def root(user: User | None = Depends(get_current_user_optional)):
    return RedirectResponse(url="/dashboard" if user else "/login", status_code=303)

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_placeholder(request: Request, user: User = Depends(get_current_user)):
    return templates.TemplateResponse(request, "base.html", {"user": user})