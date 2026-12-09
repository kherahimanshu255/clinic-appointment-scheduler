# Architecture

## What are the moving pieces, and how do they talk to each other?

**ClinicFlow** is a monolithic, server-rendered web application built with **FastAPI**, **Jinja2**, **SQLAlchemy 2.x**, and **PostgreSQL**. Rather than splitting into a separate SPA and JSON API, all HTTP routing, RBAC authorization, business-rule enforcement, and HTML rendering execute inside a single Python backend process over standard synchronous HTTP requests (`GET` and `POST-Redirect-Get`).

```mermaid
flowchart TD
    FD(("Front Desk Staff"))
    PR(("Provider Clinician"))

    subgraph Entry["1. Entry, Security & Session Layer"]
        MAIN["app/main.py<br/>(Startup DDL, Seeding, Exception Handlers)"]
        AUTH_R["app/routers/auth_routes.py<br/>(/login, /logout)"]
        AUTH["app/auth.py<br/>(bcrypt + itsdangerous Signed Cookies + RBAC)"]
        CFG["app/config.py<br/>(Env Settings)"]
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
    MAIN --> AUTH_R & DASH & SLOTS & APPTS
    AUTH_R & DASH & SLOTS & APPTS --> AUTH
    AUTH -.-> CFG
    DASH & SLOTS & APPTS --> TPL
    TPL -->|"Server-Rendered HTML / CSV"| FD & PR
    DASH & SLOTS & APPTS --> DB
    DB --> T1 & T2 & T3 & T4 & T5 & T6
```

### Component Responsibilities & Interactions

1. **Entry, Configuration & Startup (`app/main.py`, `app/config.py`):**
   - Loads `DATABASE_URL` and `SECRET_KEY` from environment variables via Pydantic `BaseSettings`.
   - On application startup, ensures all 6 tables exist (`Base.metadata.create_all`), runs idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` guards for incremental schema columns (`visit_type`, `room_name`, `alert_dismissed_at`), and invokes `seed_demo_data()` if the `users` table is empty.
   - Registers custom `401` (redirect to `/login`) and `403` (clean access-denied banner) exception handlers.
2. **Authentication & Server-Side RBAC (`app/auth.py`, `app/routers/auth_routes.py`):**
   - Validates credentials against `bcrypt` password hashes (`passlib`).
   - Issues an HMAC-signed, `HttpOnly`, `SameSite=Lax` cookie (`clinic_session`, 7-day TTL) via `itsdangerous.URLSafeTimedSerializer`.
   - Injects `get_current_user` (any authenticated staff member) and `require_front_desk` (front-desk-only endpoints) via FastAPI `Depends()`, while record-level helpers (`can_access_appointment`, `note.author_id == user.id`) enforce ownership inside route handlers.
3. **Domain Routers (`app/routers/`):**
   - **`dashboard.py` (`GET /`):** Computes role-scoped headline KPIs, status/provider breakdowns, 8-week weekly no-show trend series, and active 24h / `< 1h` unconfirmed alerts in `IST (UTC+5:30)`.
   - **`slots.py` (`/slots/*`):** Handles single-slot creation/editing/archiving, recurring weekday bulk generation with created/skipped reporting, dual-resource collision checks (`has_time_collision` for providers + `has_room_collision` for rooms/equipment), visit-type default durations (`VISIT_TYPE_DEFAULTS`), single-day `.csv` export (`/slots/export-csv`), and the printable front-desk day sheet (`/slots/day-sheet`).
   - **`appointments.py` (`/appointments/*`):** Handles server-side search/filter/sort/pagination, single-record slot booking (`open → requested`), strict status transitions (`requested → confirmed → checked_in → completed`, clock-gated `no_show`, reason-required pre-check-in `cancelled`), provider/room reassignments, many-to-many care-team management, author-only visit notes, append-only audit logging, 24h alert dismissal, and the patient waitlist queue with open-slot matching and 1-click cancellation backfill.
4. **Server-Rendered UI (`app/templates/`):**
   - 7 Jinja2 templates (`base.html`, `login.html`, `dashboard.html`, `slots.html`, `day_sheet.html`, `appointments.html`, `appointment_detail.html`) styled with Tailwind CSS, using Chart.js for the 8-week no-show chart and `@media print` CSS for the front-desk day sheet.
5. **Relational Database (`app/models.py`, `app/database.py`):**
   - SQLAlchemy 2.x ORM models backed by PostgreSQL across **6 tables**: `users`, `appointments`, `appointment_supporting_providers`, `visit_notes`, `audit_logs`, and `waitlist_entries`.

---

## Where does each piece run?

| Component | Runtime Environment | Notes |
| :--- | :--- | :--- |
| **Browser Client** | User's web browser (Desktop / Tablet) | Receives server-rendered HTML, renders Tailwind CSS & Chart.js, and submits standard HTML forms over HTTPS. No client-side secrets or business-rule filtering. |
| **Web Server & App Logic** | **Render Web Service** (Linux container running `uvicorn app.main:app`) | Executes all FastAPI routes, session signature verification, RBAC checks, collision detection, and Jinja2 template rendering in a single stateless process. |
| **Database** | **Supabase Managed PostgreSQL** (`ap-south-1` Session Pooler) | Persists all 6 relational tables (`sslmode=require`, `pool_pre_ping=True`). All credentials (`DATABASE_URL`, `SECRET_KEY`) live strictly in Render environment variables. |

---

## What is the request path for one representative user action, end to end?

**Representative Action:** A front-desk user transitions a `confirmed` appointment to `no_show` (`POST /appointments/{appointment_id}/status` with `new_status=no_show`).

1. **Browser Submission:** On `/appointments/{appointment_id}`, the front-desk staff member clicks **Mark No Show**, submitting a `POST` form with `new_status=no_show` and the `clinic_session` HTTP-only cookie.
2. **Session & Role Verification (`app/auth.py`):** FastAPI resolves `user: User = Depends(get_current_user)`. `get_current_user` verifies the HMAC signature and 7-day timestamp on `clinic_session`, extracts `user_id`, and fetches the active `User` row from PostgreSQL (raising `401` and redirecting to `/login` if invalid or expired).
3. **Record & Access Lookup (`app/routers/appointments.py`):** The handler queries `Appointment` by `appointment_id` and verifies `can_access_appointment(user, appt)` (`True` for `front_desk`; for `provider`, only if primary or supporting provider).
4. **State-Machine & Clock Validation (`IST`):**
   - Checks `new_status in ALLOWED_TRANSITIONS.get(appt.status, set())`—confirming the current status is `confirmed` (rejecting transitions from `requested`, `checked_in`, `completed`, or `cancelled` with an explanatory flash error).
   - Computes the scheduled start `datetime` in `IST (UTC+5:30)` and enforces `now_clinic > scheduled_dt`. If the appointment start time has not yet passed, the server rejects the move and redirects with `"Cannot mark No Show before the scheduled appointment start time."`
5. **Transactional Mutation & Append-Only Audit Log:**
   - Updates `appt.status = "no_show"`.
   - Inserts an immutable `AuditLog` row (`action="status_changed"`, `old_value="confirmed"`, `new_value="no_show"`, `actor_id=user.id`, `details="Status changed from confirmed to no_show"`).
   - Commits both writes atomically in one SQLAlchemy transaction (`db.commit()`).
6. **POST-Redirect-GET & Re-Render:**
   - Returns HTTP `303 See Other` to `/appointments/{appointment_id}?msg=Status+updated+to+no+show.`.
   - The browser issues `GET /appointments/{appointment_id}`, which renders `appointment_detail.html` with the updated `No Show` status badge, disabled downstream action buttons, and the new entry at the bottom of the immutable audit timeline.

---

## What did you decide *not* to build, and why?

1. **Separate React/Vue SPA + REST/GraphQL API:** Rejected in favor of FastAPI + Jinja2 server rendering. A decoupled frontend would have consumed ~30–40% of the time budget on token refresh flows, CORS configuration, client-side state synchronization, and duplicate validation logic without adding any domain value to a clinic operations tool.
2. **External Background Job Workers / Automated Reminders / Daily Email Digests:** Rejected Celery/Redis queues, SMS gateways (Twilio), and SMTP digests. Running background schedulers reliably on free-tier hosting (which sleeps after 15 minutes of inactivity) introduces missed-job failure modes and external API key dependencies; instead, unconfirmed appointments are surfaced synchronously via the live 24h / `< 1h` dashboard alert banner (Goal 10).
3. **Patient-Facing Self-Service Portal & Third Authentication Role:** Rejected building public patient registration, password resets, and insurance intake forms. The core operational problem described in the brief is front-desk and clinician coordination, so keeping patient identity as lightweight contact fields (`patient_name`, `patient_contact`) kept authentication focused on the two required staff roles.
4. **Recurring Patient Treatment Series & Per-Visit Billing Notes:** Omitted recurring multi-week patient bookings (which create complex partial-series cancellation/rescheduling states) and CPT/ICD billing ledgers (which require financial compliance rules) in favor of the four highest-impact front-desk workflow stretch features: printable day sheet, visit-type default durations, room/equipment collision guards, and waitlist cancellation backfill.
5. **Multi-Tenant Clinic Organization Isolation:** Scoped the system to a single multi-provider clinic rather than multi-clinic tenancy (`clinic_id` partitioning and org-admin onboarding), keeping queries, RBAC, and demo seeding straightforward and verifiable.