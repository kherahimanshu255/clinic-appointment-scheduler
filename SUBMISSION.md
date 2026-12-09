# Submission — ClinicFlow (Multi-Provider Clinic Appointment & Operations Scheduler)

## Links

- **GitHub repository:** https://github.com/kherahimanshu255/clinic-appointment-scheduler
- **Live application:** https://clinic-appointment-scheduler-gnks.onrender.com

---

## Notes for the reviewer

- **Cold-Start Wakeup Time:** Hosted on Render's free tier backed by Supabase PostgreSQL (`ap-south-1`). If the web container has spun down after 15 minutes of inactivity, the first request takes ~40–50 seconds to cold-start. Subsequent requests respond immediately.
- **Idempotent Startup Demo Seeding (`app/seed.py`):** On boot (`app/main.py`), `seed_demo_data()` ensures the 3 default staff accounts exist, calls `_ensure_dynamic_alerts()` so at least one `< 1h` urgent and one `1h–24h` upcoming `requested` alert exist relative to the current server clock, and then checks the `"Aarav Kulkarni (Demo)"` marker appointment so the 8-week historical dataset and today's sample schedule seed only once without duplicating across restarts. Reviewers can also create and book any new slot/appointment live to test `≤ 1h` / `≤ 24h` alert triggers and status transitions in real time.
- **Clinic Timezone & Explicit Interpretations:** All schedule guards (`no_show` start-time validation, same-day past-slot filtering, and 24h/1h unconfirmed alert windows) operate in Indian Standard Time (`IST / UTC+5:30`). Where the brief leaves operational details open, ClinicFlow implements two explicit design choices (documented in `docs/decisions.md`):
  1. `"After the slot's scheduled time has passed"` for `no_show` is enforced against the **scheduled start time** (`now_clinic > scheduled_dt`) so front desk can mark a no-show once a patient fails to arrive for their scheduled start rather than waiting until the end of a 60-minute block.
  2. **Supporting providers** on a care team have full visibility and status/cancellation permissions on shared appointments, while care-team invites/removals of other clinicians are restricted to `front_desk` and the primary provider.

---

## Demo credentials

All demo accounts share the password **`demo1234`**:

| Role | Name | Email | Password | Permissions Scope |
| :--- | :--- | :--- | :--- | :--- |
| **Front Desk** | Priya Verma | `desk@clinic.com` | `demo1234` | Clinic-wide slots, bulk generator, room assignment, booking, reassignment, cancel, alert dismissal, waitlist, CSV & printable day sheet |
| **Provider (Primary / Supporting)** | Dr. Arjun Sharma (Physical Therapy) | `dr.sharma@clinic.com` | `demo1234` | Own slots, own + supporting appointments, status transitions, care-team invites on own visits, author-only visit notes |
| **Provider (Primary / Supporting)** | Dr. Meera Nair (Dentistry) | `dr.nair@clinic.com` | `demo1234` | Own slots, own + supporting appointments, status transitions, care-team invites on own visits, author-only visit notes |

---

## Stack

| Layer | What I used | Why |
| :--- | :--- | :--- |
| **Frontend** | Server-rendered Jinja2 templates, Tailwind CSS (CDN), Chart.js | Eliminates SPA build pipelines, CORS plumbing, and client-state drift while delivering responsive UI and interactive 8-week trend charts. |
| **Backend** | Python 3, FastAPI, Uvicorn, SQLAlchemy 2.x, `passlib` (`bcrypt`), `itsdangerous` | Fast request routing, clean dependency-injected RBAC (`get_current_user`, `require_front_desk`), and stateless HMAC-signed HTTP-only session cookies. |
| **Database** | PostgreSQL 15+ (Supabase Session Pooler) | Relational integrity across 6 tables, composite care-team primary keys, and fast server-side filtering/pagination. |
| **Hosting** | Render Web Service + Supabase Cloud | Zero-cost managed hosting with environment-variable secret isolation (`DATABASE_URL`, `SECRET_KEY`) and automatic GitHub deploys. |

---

## Goal checklist

### Core Goals (1–10)

| # | Goal | Status | Notes |
| :- | :--- | :----- | :---- |
| **1** | **Accounts and roles** | Done | Email + `bcrypt` password login with constant-time dummy hash check and signed HTTP-only cookies. FastAPI dependencies (`get_current_user`, `require_front_desk`) enforce RBAC on every route—never relying on UI hiding alone. |
| **2** | **Appointment slots** | Done | Single `appointments` record starts as `open` and transitions in-place to `requested` on booking; unbooked active slots can be edited while booked/archived slots are locked; provider + room overlap checks on create, edit, and restore; soft `is_archived` with restore. |
| **3** | **Visit notes** | Done | Chronological clinical observations restricted to assigned care-team providers; server enforces `note.author_id == user.id` (`403` otherwise) on edits, displays `(edited ...)` timestamps, and records edits in `audit_logs`. |
| **4** | **Appointment status** | Done | Enforces `Requested → Confirmed → Checked In → Completed` (rejecting direct `open → requested` status jumps). Blocks `No Show` unless `status == 'confirmed'` and scheduled start time has passed (`IST`); blocks `Cancelled` after check-in or without a mandatory reason. |
| **5** | **Care team** | Done | Many-to-many `appointment_supporting_providers` table; providers see a single unified list where they are primary OR supporting across `/appointments`, `/dashboard`, `/slots/export-csv`, and `/slots/day-sheet`. |
| **6** | **Finding appointments** | Done | Executed 100% in PostgreSQL (`ILIKE` search on patient name, filters for provider/status/date range, deterministic sorting with `id` tiebreakers, and URL-encoded `LIMIT/OFFSET` pagination). Defaults to Today & Upcoming while automatically searching full history when any filter is active. |
| **7** | **Bulk availability generation** | Done | Front-desk recurring weekday generator across date ranges (capped at 366 days, 1–480 min slot lengths) reporting exact `Created` vs. `Skipped` slots, plus formula-sanitized `.csv` export (`/slots/export-csv`). |
| **8** | **A dashboard** | Done | Displays all 4 headline KPIs (*Appointments Today* excluding cancelled, *Patients Checked In Right Now*, *No-Shows This Week*, *Confirmed Appointments Upcoming*), today's status & provider breakdowns, and a Chart.js 8-week weekly no-show rate chart scoped by role. |
| **9** | **History you cannot rewrite** | Done | Append-only `audit_logs` timeline recording every booking, status change (`old → new` + actor), cancellation + reason, provider reassignment (including supporting-provider removal), room change, archive/restore of booked records, care-team add/remove, and visit note creation/edit with zero edit/delete endpoints. |
| **10** | **Unconfirmed alerts** | Done | Flags `requested` appointments within 24 hours with a live navigation bar count badge across every page; front desk can dismiss 24h alerts (`alert_dismissed_at`), while any appointment within 1 hour or overdue (`mins_away <= 60`) remains visible regardless of prior dismissal. |

### Optional Stretch Goals Implemented (4 of 9)

| Stretch Feature | Status | Implementation Summary |
| :--- | :----- | :--- |
| **Printable day sheet for the front desk** | Done | Dedicated `/slots/day-sheet` view (`app/templates/day_sheet.html`) with `@media print` stylesheet, arrival checkboxes, provider filter, full care-team display (including supporting visits for providers), and one-click Print / Save as PDF. |
| **Per-visit-type default durations** | Done | `VISIT_TYPE_DEFAULTS` (`Follow-Up Visit: 15m`, `Initial Consultation: 30m`, `Physical Therapy Session: 45m`, `Dental Procedure: 60m`) with automatic duration auto-fill on single and bulk slot forms. |
| **Room or equipment assignment alongside provider** | Done | `CLINIC_ROOMS` assignment on slot creation, editing, bulk generation, and appointment detail (`POST /appointments/{id}/room`) with dual-resource (`has_time_collision` + `has_room_collision`) overlap prevention and audit logging. |
| **Waitlist for fully booked days** | Done | `waitlist_entries` queue on `/appointments` with automatic matching against open slots, 1-click backfill into freed cancelled windows (`POST /appointments/waitlist/{entry_id}/fill-cancelled/{cancelled_appt_id}`), and actionable `+ Open Slot →` deep-links pre-filling date and provider on `/slots`. |

*(The remaining 5 stretch ideas—automated SMS/email reminders, recurring patient treatment appointments, patient self-service portal, per-visit billing notes, and daily email digests—were intentionally omitted to keep scope focused without adding external messaging workers or a third patient authentication tier.)*

---

## How much time did I actually spend? (~10.5 hrs Core + ~2.5 hrs Stretch = ~13.0 hrs Total)

- **Core Build (Goals 1–10, Deployment & Initial Docs) — ~10.5 hours (within the 12-hour budget):**
  - **Session 1 (~2.0 hrs):** PostgreSQL schema design (`models.py`), `bcrypt` auth, signed HTTP-only session cookies, and server-side RBAC dependencies (`auth.py`).
  - **Session 2 (~2.5 hrs):** Slot CRUD, minute-level provider overlap collision detection, bulk recurring slot generator with collision reporting, soft archive/restore, and single-day CSV export (`slots.py`).
  - **Session 3 (~3.0 hrs):** Single-record booking flow, strict status state machine (`no_show` clock guard & mandatory cancellation reasons), care-team permissions, author-only visit notes, immutable audit timeline, and server-side search/filter/sort/pagination (`appointments.py`).
  - **Session 4 (~1.5 hrs):** Role-scoped executive dashboard, 4 headline KPIs, status/provider breakdowns, Chart.js 8-week no-show trend, and 24h/1h dismissible/reappearing alert banners (`dashboard.py`).
  - **Session 5 (~1.5 hrs):** Idempotent demo seeding (`seed.py`), startup auto-seed hook, Render + Supabase cloud deployment, and initial documentation.
- **Optional Stretch Goals & Final Audit — ~2.5 hours:**
  - **Session 6 (~2.5 hrs):** Built 4 operational stretch features (printable day sheet, visit-type default durations, room/equipment assignment with dual-resource collision detection, and waitlist with cancellation backfill), refined UX defaults (`Today & Upcoming` views + waitlist `+ Open Slot →` deep-links), and ran a line-by-line code & documentation audit.

---

## What would you do next, with another 12 hours?

1. **Automated Integration Test Suite (`pytest` + `TestClient`):** Add automated tests covering every illegal status transition (`no_show` before start time, `cancelled` after `checked_in`, `open → requested` status bypass), dual-resource overlap edge cases, waitlist backfill, and cross-role `403` RBAC boundaries.
2. **PostgreSQL Exclusion Constraints & Row-Level Locking:** Add a PostgreSQL `EXCLUDE USING gist` constraint (or `SELECT ... FOR UPDATE` row locking during booking, reassignment, and waitlist backfill) so two front-desk clerks clicking "Book" or "Fill Freed" simultaneously cannot race past application-level collision checks.
3. **One-Click Reschedule Workflow & Supporting-Provider Overlap Guard:** Build an atomic `/appointments/{id}/reschedule` flow that moves a patient to a new open slot while preserving existing visit notes and audit history—and extend `has_time_collision()` to check supporting-provider schedules before adding a secondary clinician to a care team.
4. **Alembic Versioned Migrations & CSRF Tokens:** Replace startup `create_all()` / `ALTER TABLE IF NOT EXISTS` statements with Alembic migrations, and add signed per-session CSRF tokens on state-changing forms alongside `SameSite=Lax`.

---

## What are you least happy with in this codebase, and why?

- **Application-Layer Collision Checks Without DB Exclusion Constraints:** Both `has_time_collision()` and `has_room_collision()` load same-day rows into Python loops rather than enforcing interval non-overlap at the PostgreSQL `EXCLUDE USING gist` level, leaving a theoretical concurrency race condition under heavy parallel front-desk traffic.
- **No Supporting-Provider Schedule Conflict Check:** Primary slot creation, editing, restore, reassignment, and waitlist backfill all check provider and room collisions, but `add_supporting_provider()` does not yet warn if the supporting doctor is already booked on another appointment during that window.
- **Hardcoded Clinic Timezone (`IST = UTC+5:30`) & Startup-Anchored 8-Week Seed Data:** `CLINIC_TZ` is defined across multiple modules rather than centralized in `app/config.py`, and the 8-week historical demo bars anchor to the first database seed date rather than rolling dynamically on every boot.
- **Full-Page Post-Redirect-Get Reloads Instead of Partial Swaps:** Forms use full-page `303` Post-Redirect-Get cycles rather than partial DOM updates, which adds a full HTML round-trip on routine status transitions and filter toggles.