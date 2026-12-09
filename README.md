# ClinicFlow — Multi-Provider Clinic Appointment & Operations Scheduler

**Live Deployment:** [https://clinic-appointment-scheduler-gnks.onrender.com](https://clinic-appointment-scheduler-gnks.onrender.com)  
*(Hosted on Render free tier backed by Supabase PostgreSQL — initial cold start after inactivity takes ~40–50 seconds.)*

ClinicFlow is a full-stack, role-based clinical scheduling and operations platform built with **FastAPI**, **SQLAlchemy**, **PostgreSQL (Supabase)**, **Jinja2**, and **Tailwind CSS**. It enforces strict appointment lifecycle transitions, dual-resource (provider + room) time-overlap collision detection, multi-provider care teams, waitlist cancellation backfill, immutable audit logging, and real-time operational analytics.

- **Detailed Documentation:** [`SUBMISSION.md`](SUBMISSION.md) · [`docs/architecture.md`](docs/architecture.md) · [`docs/schema.md`](docs/schema.md) · [`docs/plan.md`](docs/plan.md) · [`docs/decisions.md`](docs/decisions.md) · [`docs/ai-prompts.md`](docs/ai-prompts.md)

---

## System Architecture

```mermaid
flowchart TD
    FD(("Front Desk Staff"))
    PR(("Provider Clinician"))

    subgraph Entry["1. Entry, Security & Session Layer"]
        MAIN["app/main.py<br/>(Startup DDL, Nav Alert Middleware, Error Handlers)"]
        SEED["app/seed.py<br/>(Idempotent Demo Seeding + Dynamic 24h/1h Alerts)"]
        AUTH_R["app/routers/auth_routes.py<br/>(/login, /logout)"]
        AUTH["app/auth.py<br/>(bcrypt + itsdangerous Signed Cookies + RBAC)"]
        CFG["app/config.py<br/>(python-dotenv + os.getenv)"]
    end

    subgraph Routers["2. Domain Routers & Business Logic"]
        DASH["app/routers/dashboard.py<br/>(KPIs, Breakdowns, 8-Wk No-Show Chart, 24h/1h Alerts)"]
        SLOTS["app/routers/slots.py<br/>(Slot CRUD, Dual Collision Guards, Bulk Gen, CSV, Day Sheet)"]
        APPTS["app/routers/appointments.py<br/>(Booking, State Machine, Care Team, Notes, Audit, Waitlist)"]
    end

    subgraph UI["3. Presentation Layer (app/templates/)"]
        TPL["7 Jinja2 Templates + Tailwind CSS + Chart.js<br/>(base, login, dashboard, slots, day_sheet, appointments, appointment_detail)"]
    end

    subgraph Data["4. Persistence Layer (Supabase PostgreSQL)"]
        DB["app/database.py & app/models.py"]
        T1[("users")]
        T2[("appointments")]
        T3[("appointment_supporting_providers")]
        T4[("visit_notes")]
        T5[("audit_logs")]
        T6[("waitlist_entries")]
    end

    FD & PR -->|"HTTPS (Signed Session Cookie)"| MAIN
    MAIN -.-> SEED
    MAIN --> AUTH_R & AUTH
    AUTH -.-> CFG
    AUTH --> DASH & SLOTS & APPTS
    DASH & SLOTS & APPTS --> TPL
    TPL -->|"Server-Rendered HTML / CSV"| FD & PR
    DASH & SLOTS & APPTS --> DB
    DB --> T1 & T2 & T3 & T4 & T5 & T6
```

---

## Demo Credentials
All demo accounts use the password **`demo1234`** (the database idempotently seeds demo users, 8 weeks of historical visits, active multi-provider appointments, a sample waitlist entry, and dynamic 24h/1h confirmation alerts on startup):

| Role | Staff Member | Email | Password |
| :--- | :--- | :--- | :--- |
| **Front Desk Administrator** | Priya Verma | `desk@clinic.com` | `demo1234` |
| **Provider (Physical Therapy)** | Dr. Arjun Sharma | `dr.sharma@clinic.com` | `demo1234` |
| **Provider (Dentistry)** | Dr. Meera Nair | `dr.nair@clinic.com` | `demo1234` |

---

## Core Engineering Features (10 Main Goals)

1. **Accounts & Server-Side RBAC:** Email + salted `bcrypt` password login with constant-time dummy hash verification, HMAC-signed HTTP-only session cookies (`itsdangerous`), generic `401` enumeration-safe error responses, and server-side FastAPI dependency guards (`get_current_user`, `require_front_desk`).
2. **Unified Appointment Slots & Overlap Protection:** Single-record lifecycle where slots start as `open` and transition in-place to `requested` upon booking, enforcing minute-interval overlap collision checks (`[start_min, end_min)`), edit locking once booked or archived, and soft archiving (`is_archived = True`) with collision-checked restore.
3. **Author-Restricted Clinical Visit Notes:** Chronological clinical observations restricted to assigned care-team providers, enforcing `note.author_id == user.id` (`403` otherwise) on edits, displaying `(edited ...)` timestamps, and recording previous text in `audit_logs`.
4. **Deterministic Appointment State Machine:** Enforces `requested -> confirmed -> checked_in -> completed` (rejecting direct `open -> requested` status transitions), rejecting `no_show` until the scheduled start time has passed in clinic local time (`IST / UTC+5:30`), and blocking `cancelled` after check-in or without a mandatory cancellation reason.
5. **Multi-Provider Care Teams:** Many-to-many secondary clinician assignments (`appointment_supporting_providers`) presenting providers with a unified view of primary and supporting visits across the dashboard, appointment registry, CSV export, and printable day sheet.
6. **Server-Side Search, Filtering & Pagination:** PostgreSQL-backed appointment registry supporting case-insensitive (`ILIKE`) patient search, multi-facet filters (provider, status, date range), deterministic multi-field sorting with `id` tiebreakers, and URL-encoded `LIMIT/OFFSET` pagination.
7. **Recurring Bulk Availability Generation & CSV Export:** Front-desk weekday schedule generator across date ranges (validated up to 366 days and 1–480 min slot durations) reporting exact `Created` vs. `Skipped` counts with collision/past-time diagnostics, paired with formula-sanitized `.csv` schedule exports (`/slots/export-csv`).
8. **Role-Scoped Executive Dashboard:** Real-time daily KPI cards (*Appointments Today* excluding cancelled, *Patients Checked In Right Now*, *No-Shows This Week*, *Confirmed Appointments Upcoming*), status and provider workload breakdowns, and a Chart.js 8-week weekly no-show rate trend scoped by user role.
9. **Immutable Audit Trail:** Append-only `audit_logs` timeline recording every booking, status transition (`old -> new` + actor), cancellation reason, provider reassignment (including automatic supporting-role removal), room change, archive/restore of booked records, care-team update, and visit note creation/edit with zero edit or delete endpoints.
10. **Time-Tiered Unconfirmed Appointment Alerts:** Flags `requested` visits within 24 hours with a live navigation bar count badge across every page, allowing front-desk staff to dismiss 24-hour alerts (`alert_dismissed_at`) while automatically resurfacing any visit still unconfirmed within 1 hour or overdue (`mins_away <= 60`) with 1-click confirmation.

---

## Extended Operational Features (4 Stretch Goals)

1. **Printable Front-Desk Day Sheet:** Dedicated `/slots/day-sheet` operational schedule view with `@media print` styling, patient arrival checkboxes, provider filtering, full care-team listings, and one-click Print / Save as PDF.
2. **Per-Visit-Type Default Durations:** Pre-configured clinical templates (`Follow-Up Visit: 15m`, `Initial Consultation: 30m`, `Physical Therapy Session: 45m`, `Dental Procedure: 60m`) that automatically populate slot durations across single and bulk scheduling forms.
3. **Room & Equipment Assignment with Dual-Resource Collision Checks:** Allocates treatment rooms and equipment (`CLINIC_ROOMS`) during slot creation, editing, bulk generation, and appointment detail updates (`POST /appointments/{id}/room`), enforcing both clinician (`has_time_collision`) and room (`has_room_collision`) overlap prevention alongside audit logging.
4. **Waitlist Queue & Cancellation Backfill:** Tracks unscheduled demand (`waitlist_entries`) on `/appointments`, surfaces matching open slots automatically, enables 1-click backfill into freed cancelled appointment windows (`POST /appointments/waitlist/{entry_id}/fill-cancelled/{cancelled_appt_id}`), and provides deep-links to pre-fill new open slots on `/slots`.

---

## Tech Stack
- **Backend:** Python 3, FastAPI, Uvicorn, SQLAlchemy 2.x (using classic `declarative_base` and `db.query()` ORM patterns)
- **Database:** PostgreSQL 15+ (Supabase Session Pooler, 6 relational tables)
- **Frontend:** Server-rendered Jinja2 Templates, Tailwind CSS, Chart.js
- **Security & Auth:** `passlib[bcrypt]`, `itsdangerous` signed HTTP-only cookies
- **Deployment:** Render Web Service (`Build: pip install -r requirements.txt` · `Start: uvicorn app.main:app --host 0.0.0.0 --port $PORT`)

---

## Local Setup

1. **Clone the repository and create a virtual environment:**
   ```bash
   git clone [https://github.com/kherahimanshu255/clinic-appointment-scheduler.git](https://github.com/kherahimanshu255/clinic-appointment-scheduler.git)
   cd clinic-appointment-scheduler
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables in `.env`:**
   ```env
   DATABASE_URL=postgresql://user:password@localhost:5432/clinicflow
   SECRET_KEY=your-random-secret-key
   ```

4. **Start the server:**
   ```bash
   uvicorn app.main:app --reload
   ```
   Open `http://127.0.0.1:8000` in your browser. Tables and demo seed data initialize automatically on startup.