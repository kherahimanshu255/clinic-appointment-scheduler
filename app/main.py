from fastapi import FastAPI
from app.database import engine, Base
from app import models  # Ensures all models are registered before create_all

# Creates all tables in Supabase automatically on startup
Base.metadata.create_all(bind=engine)

app = FastAPI(title="Clinic Appointment Scheduler")

@app.get("/")
def health_check():
    return {"status": "ok", "message": "Connected to Supabase PostgreSQL!"}