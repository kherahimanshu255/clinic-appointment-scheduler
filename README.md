# ClinicFlow — Multi-Provider Clinic Appointment & Operations Scheduler

**Live Deployment:** [https://clinic-appointment-scheduler-gnks.onrender.com](https://clinic-appointment-scheduler-gnks.onrender.com)  
*(Hosted on Render free tier backed by Supabase PostgreSQL — initial cold start after inactivity takes ~40–50 seconds.)*

ClinicFlow is a full-stack, role-based clinical scheduling and operations platform built with **FastAPI**, **SQLAlchemy**, **PostgreSQL (Supabase)**, **Jinja2**, and **Tailwind CSS**. It enforces strict appointment lifecycle transitions, minute-level time-overlap collision detection, multi-provider care teams, immutable audit logging, and real-time operational analytics.

* **Detailed Documentation:** [`SUBMISSION.md`](SUBMISSION.md) · [`docs/architecture.md`](docs/architecture.md) · [`docs/schema.md`](docs/schema.md) · [`docs/plan.md`](docs/plan.md) · [`docs/decisions.md`](docs/decisions.md) · [`docs/ai-prompts.md`](docs/ai-prompts.md)

---

## Demo Credentials
All demo accounts use the password **`demo1234`** (the database idempotently seeds 8 weeks of historical visits, active multi-provider appointments, and imminent confirmation alerts on startup):

| Role | Staff Member | Email | Password |
| :--- | :--- | :--- | :--- |
| **Front Desk Administrator** | Priya Verma | `desk@clinic.com` | `demo1234` |
| **Provider (Physical Therapy)** | Dr. Arjun Sharma | `dr.sharma@clinic.com` | `demo1234` |
| **Provider (Dentistry)** | Dr. Meera Nair | `dr.nair@clinic.com` | `demo1234` |

---

## Core Engineering Features

### 1. Server-Side RBAC & Authentication
* Salted `bcrypt` password hashing and HMAC-signed HTTP-only session cookies (`itsdangerous`).
* Server-side FastAPI dependency guards (`get_current_user`, `require_front_desk`) enforce role and record-level permissions on every route rather than relying on UI hiding.
* Generic `401` login responses prevent account enumeration.

### 2. Availability Slots, Overlap Prevention & Bulk Scheduling
* **Unified Single-Record Lifecycle:** Slots begin as `status = 'open'` and transition in-place to `requested` upon booking—preserving a single unbroken record and audit timeline.
* **Minute-Interval Collision Detection:** Blocks overlapping schedules per provider and date (`existing_start < new_end AND existing_end > new_start`).
* **Recurring Bulk Generator & CSV Export:** Front-desk staff can generate recurring weekday slot blocks with a Created vs. Skipped conflict report and export single-day schedules as `.csv`.
* **Soft Archiving:** Slots are soft-archived (`is_archived = True`) with restore support so historical visit notes and audit logs are never orphaned.

### 3. Strict Appointment State Machine & Care Teams
* **Enforced Lifecycle:** `requested → confirmed → checked_in → completed`, plus terminal `no_show` and `cancelled` states.
* **Domain Guards:** Rejects `no_show` until the scheduled start time has passed in clinic local time (`IST / UTC+5:30`), blocks cancellation after `checked_in`, and requires a mandatory cancellation reason.
* **Multi-Provider Care Teams:** Supports a primary provider alongside multiple supporting clinicians (`appointment_supporting_providers`). Primary providers and front desk manage team assignments, while supporting providers can self-remove without modifying peer assignments.
* **Author-Only Clinical Notes:** Chronological visit notes restricted to assigned care-team clinicians, enforcing `note.author_id == user.id` on edits.

### 4. Immutable Audit Trail & Executive Analytics
* **Append-Only Audit Timeline:** Every booking, status transition, cancellation reason, provider reassignment, care-team update, and note addition is recorded in `audit_logs` with zero edit or delete endpoints.
* **Role-Scoped Dashboard & 8-Week Trend:** Displays today's KPIs, status/provider breakdowns, a Chart.js 8-week weekly no-show rate trend, and real-time **1-hour urgent** / **24-hour follow-up** banners for unconfirmed visits with 1-click confirmation.

---

## Tech Stack
* **Backend:** Python 3, FastAPI, Uvicorn, SQLAlchemy 2.x
* **Database:** PostgreSQL 15+ (Supabase Session Pooler)
* **Frontend:** Server-rendered Jinja2 Templates, Tailwind CSS, Chart.js
* **Security & Auth:** `bcrypt`, `itsdangerous` signed HTTP-only cookies
* **Deployment:** Render Web Service

---

## Local Setup (Optional)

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
   DATABASE_URL=postgresql://user:password@host:5432/dbname
   SECRET_KEY=your-random-secret-key
   ```

4. **Start the server:**
   ```bash
   uvicorn app.main:app --reload
   ```
   Open `http://127.0.0.1:8000` in your browser. Tables and demo seed data initialize automatically on startup.