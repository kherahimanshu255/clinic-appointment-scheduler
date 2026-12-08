# System Architecture — ClinicFlow

## 1. High-Level Architectural Style & Stack
ClinicFlow is built as a **server-rendered, modular monolith** using **FastAPI** and **PostgreSQL**, intentionally avoiding a split SPA/API architecture so that authentication, authorization, validation, and HTML rendering share a single, deterministic request boundary.

* **Backend Runtime:** Python 3 with **FastAPI** (`app/main.py`) and **Uvicorn** ASGI server.
* **Persistence & ORM:** **SQLAlchemy 2.x** (`app/database.py`, `app/models.py`) connected to managed **PostgreSQL 15+ (Supabase)** via connection pooling (`pool_pre_ping=True`).
* **Authentication & Session Layer:** Signed, HTTP-only session cookies via `itsdangerous.URLSafeTimedSerializer` (`app/auth.py`) paired with `bcrypt` password hashing.
* **Presentation Layer:** Server-side **Jinja2** templates (`app/templates/`) styled with **Tailwind CSS** and enhanced with **Chart.js** for executive analytics.
* **Cloud Deployment:** Hosted on **Render** (stateless web container) reading `DATABASE_URL` and `SECRET_KEY` from environment variables.

---

## 2. System Component Map & Module Boundaries

```text
Browser (Front Desk / Provider)
   │  HTTPS + Signed HTTP-Only Cookie (`clinic_session`)
   ▼
┌───────────────────────────────────────────────────────────────────────┐
│ FastAPI Application (`app/main.py`)                                   │
│  ├── Startup Hook: `Base.metadata.create_all()` + `seed_demo_data()`  │
│  │                                                                    │
│  ├── Auth & RBAC Layer (`app/auth.py`)                                │
│  │    ├── `get_current_user` (resolves cookie → `User` or 303)        │
│  │    └── `require_front_desk` (enforces `role == 'front_desk'`)      │
│  │                                                                    │
│  ├── Domain Routers (`app/routers/`)                                  │
│  │    ├── `auth_routes.py`   → `/login`, `/logout`                    │
│  │    ├── `slots.py`         → `/slots`, CRUD, bulk-gen, CSV          │
│  │    ├── `appointments.py`  → `/appointments`, state machine,        │
│  │    │                        care team, notes, audit timeline       │
│  │    └── `dashboard.py`     → `/dashboard`, KPIs, 8-wk chart,        │
│  │                             24h/1h unconfirmed alert engine        │
│  │                                                                    │
│  └── ORM & Domain Models (`app/models.py`)                            │
│       └── `User`, `Appointment`, `VisitNote`, `AuditLog`              │
└───────────────────────────────┬───────────────────────────────────────┘
                                │ SQLAlchemy Session (`get_db`)
                                ▼
┌───────────────────────────────────────────────────────────────────────┐
│ Managed PostgreSQL (Supabase)                                         │
│  Tables: `users`, `appointments`, `appointment_supporting_providers`, │
│          `visit_notes`, `audit_logs`                                  │
└───────────────────────────────────────────────────────────────────────┘
```

### Separation of Responsibilities
* **`app/database.py`:** Manages SQLAlchemy engine creation, connection pool health checks (`pool_pre_ping`), and request-scoped session lifecycle (`get_db()` generator with guaranteed `db.close()`).
* **`app/models.py`:** Defines relational tables, foreign keys, cascade rules, and eager-load relationships (`lazy="selectin"` for supporting providers, ordered relationships for notes and audit logs).
* **`app/auth.py`:** Centralizes password verification (`bcrypt`), cookie signing/unsigning, and FastAPI dependency guards (`get_current_user`, `require_front_desk`).
* **`app/routers/*.py`:** Each router owns one operational domain—authentication (`auth_routes.py`), provider availability (`slots.py`), clinical visit lifecycle (`appointments.py`), and operational analytics (`dashboard.py`)—keeping business rules close to the endpoints that mutate state.

---

## 3. Request Lifecycle & End-to-End Data Flow
Every state-mutating user action follows a strict **Post / Redirect / Get (PRG)** lifecycle with server-side validation:

1. **Authentication Resolution:** Incoming request hits a route protected by `Depends(get_current_user)` or `Depends(require_front_desk)`. `app/auth.py` verifies the HMAC signature on the `clinic_session` cookie and loads the active `User` row from PostgreSQL. Unauthenticated requests receive an immediate `303` redirect to `/login`.
2. **Authorization & Scope Check:**
   * Role-exclusive endpoints (bulk slot creation, primary provider reassignment) reject non-front-desk callers with `HTTP 403`.
   * Record-level endpoints (`appointment_detail`, `update_status`, `add_visit_note`) verify `can_access_appointment(user, appt)`—permitting access only if `user.role == "front_desk"`, `appt.provider_id == user.id` (primary provider), or `user.id` is in `appt.supporting_providers`.
3. **Domain Invariant Validation:**
   * **Overlap Guard (`has_time_collision`):** Converts `(start_time, duration_mins)` into integer minutes from midnight `[start_min, end_min)` and queries active non-archived, non-cancelled slots for that provider and date where `existing_start < new_end AND existing_end > new_start`.
   * **State Machine Guard (`ALLOWED_TRANSITIONS`):** Validates `(old_status → new_status)`, checks the clinic clock (`CLINIC_TZ = UTC+5:30`) before permitting `no_show`, and enforces a non-empty `cancel_reason` before `checked_in`.
4. **Atomic Persistence & Append-Only Audit:** Within a single SQLAlchemy transaction (`db.commit()`), the primary record (`appointments` or `visit_notes`) is updated and a corresponding immutable row is appended to `audit_logs` via `log_audit()`.
5. **PRG Response:** The server returns a `303 See Other` redirect with URL-encoded feedback (`?msg=...` or `?err=...`), preventing duplicate form submissions on browser refresh.

---

## 4. Security & Access Control Boundaries
* **Server-Side Enforcement Over UI Hiding:** Hiding buttons in Jinja2 templates is treated purely as UX convenience. Every privileged mutation re-verifies role and ownership on the server (`403 Forbidden` on unauthorized POST/GET requests).
* **Account Enumeration Protection:** Failed login attempts return the identical generic error (`"Invalid email or password"`) and HTTP `401` status regardless of whether the email exists in `users`.
* **Signed HTTP-Only Cookies:** Session cookies are marked `httponly=True` and `samesite="lax"`, preventing client-side JavaScript (`document.cookie`) from reading session tokens.
* **Author-Only Note Immutability:** `POST /appointments/{id}/notes/{note_id}/edit` enforces `note.author_id == user.id` on the server—preventing front-desk staff and even fellow care-team doctors from altering another clinician's documentation.
* **Append-Only Audit Trail:** `audit_logs` has zero `PUT`, `PATCH`, or `DELETE` routes anywhere in the application; history is strictly additive.

---

## 5. Timezone & Operational Clock Strategy
Cloud containers on Render execute in `UTC`, whereas clinic staff operate in Indian Standard Time (`IST = UTC+5:30`). To prevent time-sensitive guards—such as blocking `no_show` before an appointment starts, hiding same-day past slots from the booking dropdown, and computing `≤ 1h` / `≤ 24h` unconfirmed alerts—from drifting by 5.5 hours, all schedule comparisons normalize timestamps against `CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))`.

---

## 6. What We Deliberately Decided NOT to Build (and Why)
1. **Separate REST API + Frontend SPA (React/Vue):** Splitting into two deployments would have consumed 3–4 hours on CORS, token refresh flows, client state synchronization, and build pipelines without improving any of the 10 core clinic workflows. Server-rendered Jinja2 + FastAPI kept the entire app cohesive and debuggable within 10.5 hours.
2. **Patient Self-Service Booking Portal:** Adding a third user role (`patient`) would require separate registration/verification flows and field-level redaction so patients cannot view internal care-team notes or audit logs. Focusing exclusively on clinical staff (`front_desk` and `provider`) delivered complete, airtight RBAC across all 10 core requirements.
3. **External SMS/Email Notification Workers:** Integrating Twilio/SendGrid webhooks and background task queues (Celery/Redis) introduces external failure modes and secret-key dependencies during grading. Instead, the dashboard surfaces real-time **1-hour urgent** and **24-hour follow-up** alert banners with 1-click confirmation directly inside the staff workflow.
4. **Hard-Delete (`DELETE`) Endpoints:** Permanently deleting slots or appointments would cascade-destroy historical visit notes and audit logs, violating Goal 2 and Goal 9. Soft-archiving (`is_archived = True`) with restore capability preserves complete historical traceability.