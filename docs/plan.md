# Plan

## How did you break the work into sessions?

I split the project into **6 focused sessions**—**5 core sessions (~10.5 hours)** to deliver all 10 mandatory goals, cloud deployment, and initial documentation inside the 12-hour budget, followed by **1 stretch & polish session (~2.5 hours)** after verifying the core product ahead of schedule:

- **Session 1 (~2.0 hrs) — Foundation, Schema & Server-Side Auth (Goal 1):**
  - Scaffolded FastAPI, SQLAlchemy 2.x, Jinja2 templates, and Supabase PostgreSQL connection pooling (`app/config.py`, `app/database.py`, `app/main.py`).
  - Defined initial core models (`User`, `Appointment`, `AppointmentSupportingProvider`, `VisitNote`, `AuditLog`) in `app/models.py`.
  - Built `bcrypt` password hashing, signed `HttpOnly` session cookies (`itsdangerous`), login/logout routes, and FastAPI RBAC dependencies (`get_current_user`, `require_front_desk`) in `app/auth.py`.
- **Session 2 (~2.5 hrs) — Slot Management, Bulk Generator & CSV Export (Goals 2 & 7):**
  - Built single-slot creation, unbooked-slot editing, and soft archive/restore (`is_archived`) in `app/routers/slots.py` and `app/templates/slots.html`.
  - Implemented minute-level provider interval overlap detection (`has_time_collision`) and `IST (UTC+5:30)` past-time guards.
  - Built the front-desk recurring weekday bulk slot generator with an itemized `Created` vs. `Skipped` conflict report, plus single-day `.csv` schedule export (`/slots/export-csv`).
- **Session 3 (~3.0 hrs) — Booking Flow, State Machine, Care Team, Notes, Audit & QA Hardening (Goals 2–6, 9):**
  - Implemented single-record slot booking (`open → requested`), strict status transitions (`requested → confirmed → checked_in → completed`, clock-gated `no_show`, reason-required pre-check-in `cancelled`), front-desk provider reassignment, many-to-many care-team management, author-only visit notes (`403` on non-author edits), append-only `audit_logs`, and server-side search/filter/sort/pagination in `app/routers/appointments.py`.
  - **Cross-Account QA & Edge-Case Hardening:** Tested multi-role flows across `desk@clinic.com`, `dr.sharma@clinic.com`, and `dr.nair@clinic.com`, catching and fixing two subtle edge cases:
    1. Hiding earlier same-day past open slots from the booking dropdown (`Appointment.start_time > current_time_clinic` on `today_clinic`).
    2. Restricting supporting providers from inviting or removing peer clinicians (limiting care-team invites to `front_desk` or the primary provider, while letting supporting providers self-remove).
- **Session 4 (~1.5 hrs) — Role-Scoped Dashboard, 8-Week Chart & 24h/1h Alerts (Goals 8 & 10):**
  - Built `app/routers/dashboard.py` and `app/templates/dashboard.html` with all 4 headline KPIs (*Appointments Today*, *Patients Checked In Right Now*, *No-Shows This Week*, *Confirmed Appointments Upcoming*), today's status and provider breakdowns, and a Chart.js 8-week weekly no-show trend chart.
  - Implemented Goal 10 unconfirmed alerts (`< 24h` dismissible via `alert_dismissed_at`, remaining visible inside `≤ 1h` regardless of prior dismissal).
- **Session 5 (~1.5 hrs) — Idempotent Seeding, Render + Supabase Deployment & Initial Docs:**
  - Wrote `app/seed.py` to ensure default users, refresh dynamic `≤ 1h` / `1h–24h` alerts on boot, and seed 8 weeks of historical visits, multi-provider care-team appointments, and open slots once using the `"Aarav Kulkarni (Demo)"` marker check.
  - Deployed to Render Web Service + Supabase PostgreSQL (`ap-south-1`), verified live end-to-end flows, and wrote initial documentation.
- **Session 6 (~2.5 hrs) — Optional Stretch Goals (4 of 9), UX Polish & Line-by-Line Audit:**
  - Added 4 high-impact front-desk operational stretch features:
    1. **Printable Day Sheet** (`/slots/day-sheet` + `app/templates/day_sheet.html` with `@media print` styling and arrival checkboxes).
    2. **Per-Visit-Type Default Durations** (`VISIT_TYPE_DEFAULTS` with automatic duration sync on slot creation and bulk forms).
    3. **Room / Equipment Assignment & Dual-Resource Collision Guards** (`CLINIC_ROOMS` + `has_room_collision()` across slot creation, editing, restore, bulk generation, room updates, and waitlist backfill).
    4. **Waitlist for Fully Booked Days** (`WaitlistEntry` table, FIFO waitlist queue on `/appointments`, open-slot matching, and 1-click backfill into freed cancelled windows without mutating cancelled audit history).
  - Added idempotent startup `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` guards in `app/main.py` so the live Supabase schema upgraded cleanly without wiping seeded historical data.
  - Refined UX defaults (`Today & Upcoming` default filter on `/slots` and `/appointments`, automatic full-history expansion when searching/filtering, and waitlist `+ Open Slot →` deep-links pre-filling date and provider on `/slots`), then audited all code and documentation files line by line.

---

## What order did you build in, and why that order?

I built strictly **bottom-up by dependency and risk**:

1. **Data Model & Server-Side RBAC First (Session 1):** Every downstream route depends on `User`, `Appointment`, and verified role/ownership checks. Locking down `get_current_user` and `require_front_desk` up front meant no route was ever written without server-side authorization.
2. **Supply Side (`slots.py`) Before Demand Side (`appointments.py`) (Sessions 2 → 3):** Appointments cannot exist without availability slots, and booking/reassignment logic reuses `has_time_collision()` and `has_room_collision()` built during slot management.
3. **Core Lifecycle & Audit Trail Before Analytics & Alerts (Sessions 3 → 4):** Dashboard KPIs, the 8-week no-show chart, and 24h/1h alert banners are read-only projections over appointment states (`confirmed`, `checked_in`, `completed`, `no_show`, `requested`). Validating every state transition and QA edge case first ensured dashboard metrics and alerts reflected accurate data.
4. **Cloud Deployment & Verification Before Optional Stretch Features (Sessions 5 → 6):** Deploying all 10 mandatory goals early eliminated last-minute hosting surprises and left clean runway to add the 4 stretch features with safe `ALTER TABLE IF NOT EXISTS` schema upgrades.

---

## What did you estimate versus what it actually took?

| Workstream | Estimated | Actual | Variance & Notes |
| :--- | :---: | :---: | :--- |
| **Session 1: Auth, RBAC & Core Models (Goal 1)** | 2.0 hrs | 2.0 hrs | On target; SQLAlchemy + `itsdangerous` signed cookies worked cleanly. |
| **Session 2: Slots, Collision Checks, Bulk Gen & CSV (Goals 2, 7)** | 2.0 hrs | 2.5 hrs | +0.5 hr for `IST` timezone edge cases and structured bulk `Created`/`Skipped` reporting. |
| **Session 3: Booking, State Machine, Care Team, Notes, Search & QA (Goals 3–6, 9)** | 3.0 hrs | 3.0 hrs | On target, including cross-account QA fixes for same-day past slots and care-team invite permissions. |
| **Session 4: Dashboard KPIs, 8-Week Chart & Alerts (Goals 8, 10)** | 2.0 hrs | 1.5 hrs | -0.5 hr saved using Tailwind utility cards and Chart.js CDN. |
| **Session 5: Demo Seeding, Render/Supabase Deploy & Initial Docs** | 2.0 hrs | 1.5 hrs | -0.5 hr; Supabase Session Pooler + Render connected smoothly on first deploy. |
| **Core Subtotal (Goals 1–10)** | **11.0 hrs** | **~10.5 hrs** | **Finished 0.5 hrs under the 11.0 hr core estimate (and 1.5 hrs under the 12.0 hr budget).** |
| **Session 6: 4 Stretch Features, UX Polish & Full Audit** | *Optional (~1.0–2.0 hrs)* | **~2.5 hrs** | Built printable day sheet, visit-type durations, room collisions, and waitlist backfill. |
| **Total Combined Effort** | **11.0 hrs Core (+ Optional Stretch)** | **~13.0 hrs** | **~10.5 hrs Core + ~2.5 hrs Stretch.** |

---

## What did you cut when you ran short?

All **10 mandatory goals** were completed in full (~10.5 hours), plus **4 of the 9 optional stretch ideas** (~2.5 hours). To keep scope disciplined and avoid introducing external background daemons or a third patient login tier, I intentionally cut the remaining **5 optional stretch ideas** and two nice-to-have enhancements:

- **Cut Stretch Ideas (5 of 9):**
  - *Automated SMS/email reminders* and *daily email digests of tomorrow's unconfirmed appointments* (would require external SMTP/Twilio credentials and a cron/worker process resilient to free-tier container sleep).
  - *Patient-facing self-service booking portal* (would require a third authentication role, public registration/password reset, and patient-scoped privacy rules).
  - *Recurring patient treatment series* and *per-visit billing notes* (would add multi-visit series cancellation states and financial ledger workflows outside core clinic scheduling).
- **Cut Engineering Nice-to-Haves:**
  - *Partial DOM / HTMX swaps* (kept standard `303` Post-Redirect-Get submissions for predictable flash banners) and *automated `pytest` integration tests* (verified manually across all three demo accounts instead).