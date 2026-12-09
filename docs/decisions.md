# Decisions

## Decision 1: Unified Single-Table Slot & Appointment Model (`appointments`)

- **Chose:** Store unbooked availability slots (`status = 'open'`, `patient_name = NULL`) and booked appointments (`requested → confirmed → checked_in → completed / no_show / cancelled`) in a single `appointments` table, mutating the row in-place upon booking.
- **Rejected:** Two separate tables (`slots` and `appointments`) joined by a foreign key (`slot_id`).
- **Why:** Keeping a single record from slot creation through completion attaches the entire `audit_logs` timeline (`appointment_id`) to one primary key without stitching logs across two tables, simplifies `has_time_collision()` to a single-table interval check, and eliminates any risk of an open slot and a booked appointment drifting out of sync.

---

## Decision 2: Server-Rendered Jinja2 Monolith Over Split SPA + REST API

- **Chose:** A single FastAPI application rendering server-side Jinja2 templates styled with Tailwind CSS and Chart.js, using standard HTML forms and `303` Post-Redirect-Get responses.
- **Rejected:** A decoupled React/Vue single-page frontend communicating with a FastAPI JSON API.
- **Why:** A split architecture would have spent 3–4 hours on CORS policies, client-side token refresh plumbing, duplicate validation schemas, and two separate deployments. Server rendering guarantees that every response reflects fresh server-authorized state with zero client-side RBAC leakage.

---

## Decision 3: HMAC-Signed HTTP-Only Cookies (`itsdangerous`) Over `localStorage` JWTs

- **Chose:** Stateless, HMAC-signed HTTP-only session cookies (`clinic_session`, `httponly=True`, `samesite="lax"`, `secure=True` over HTTPS, 7-day expiry) generated via `itsdangerous.URLSafeTimedSerializer`.
- **Rejected:** Bearer JWTs stored in browser `localStorage` or a server-side Redis session store.
- **Why:** `HttpOnly` prevents XSS scripts (`document.cookie`) from reading tokens, and `SameSite=Lax` mitigates cross-site POST forgery on top-level navigations while requiring zero external Redis infrastructure on free-tier hosting.

---

## Decision 4: Constant-Time Generic `401` Login Response (Anti-Enumeration)

- **Chose:** Return an identical generic error (`"Invalid email or password."`) with HTTP `401` regardless of whether the email exists or the password is wrong, executing a dummy `verify_password` check against a fixed `bcrypt` hash when the user lookup misses.
- **Rejected:** Specific error messages distinguishing `"Email not found"` from `"Incorrect password"`, or returning early before running `bcrypt`.
- **Why:** Follows OWASP authentication best practices so an unauthenticated caller cannot probe `/login` via error text or response-time differences to enumerate valid staff email addresses.

---

## Decision 5: Asymmetric Care-Team Permissions (Primary vs. Supporting Providers)

- **Chose:** Initially allowed any care-team member to add or remove supporting providers on a shared appointment, then reversed this to grant `front_desk` and the **primary scheduling provider** (`appt.provider_id == user.id`) permission to add or remove any supporting clinician while restricting **supporting providers** to removing only themselves (`provider_id == user.id`).
- **Rejected:** Giving all care-team members equal administrative control over adding and removing peer clinicians.
- **Why:** A secondary specialist invited to assist on a visit should be able to view the visit, write clinical notes, and step off the care team, but should not be able to invite external providers or remove peer clinicians from another doctor's appointment.
- **Later reversed:** In the initial Session 3 implementation, any clinician on the care team could add or remove supporting providers. During cross-account QA with `dr.sharma@clinic.com` and `dr.nair@clinic.com`, I recognized that a supporting provider could remove fellow supporting clinicians or alter the primary doctor's care team—and reversed that behavior so invites are restricted to `front_desk` or the primary provider and supporting clinicians can only self-remove.

---

## Decision 6: Explicit Clinic Timezone (`CLINIC_TZ = UTC+5:30`) Normalization

- **Chose:** Normalize all scheduling comparisons (`no_show` start-time validation, same-day past-slot filtering, and 24h / `≤ 1h` unconfirmed alert windows) to `CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))`.
- **Rejected:** Using naive `datetime.now()` or container-local `UTC` timestamps.
- **Why:** Render containers run in `UTC`, whereas clinic operations occur in `IST (UTC+5:30)`. Without explicit timezone normalization, a 5.5-hour clock skew would either block valid `no_show` markings after a visit's start time or miscalculate urgent 1-hour alerts in production.

---

## Decision 7: Scope Expansion & Startup Schema Evolution for Stretch Features

- **Chose:** Initially scoped the build strictly to the 10 mandatory core goals (`Base.metadata.create_all()` only, zero stretch features) to protect data integrity within the 12-hour budget, then expanded in Session 6 to add four operational stretch features with idempotent startup `ALTER TABLE` guards.
- **Rejected:** Building optional stretch features alongside the initial core pass or dropping/recreating the live Supabase database when adding columns later.
- **Why:** Deferring stretch features during Sessions 1–5 guaranteed that every core state-machine rule, RBAC guard, and audit invariant was rock-solid and deployed first.
- **Later reversed:** After completing all 10 core goals, deployment, and initial documentation in ~10.5 hours, I reversed the "zero stretch features" decision in Session 6 to build four high-impact front-desk features (`day_sheet.html`, `visit_type` default durations, `room_name` dual-resource collision checks, and `waitlist_entries` with cancellation backfill). Because `Base.metadata.create_all()` does not alter existing PostgreSQL tables, I added idempotent `ALTER TABLE appointments ADD COLUMN IF NOT EXISTS` statements in `app/main.py` so the live Supabase database upgraded cleanly without wiping the seeded 8-week historical data.

---

## Decision 8: Cancellation-Preserving Waitlist Backfill Over Overwriting Cancelled Rows

- **Chose:** When backfilling a freed cancelled window from the waitlist (`POST /appointments/waitlist/{entry_id}/fill-cancelled/{cancelled_appt_id}`), create a new `Appointment` row for the waitlisted patient and link `waitlist_entries.fulfilled_appointment_id` to it while leaving the original `cancelled` appointment and its `audit_logs` untouched.
- **Rejected:** Resetting the cancelled `Appointment` row back to `requested` and overwriting its `patient_name`.
- **Why:** Overwriting a cancelled appointment would violate Goal 9 (*History you cannot rewrite*) by erasing or muddying the prior patient's cancellation reason and audit timeline. Creating a linked replacement appointment preserves 100% immutable history for the cancelled visit while giving the newly scheduled patient a clean audit trail.

---

## Decision 9: Explicit Brief Interpretations (`no_show` Start-Time Rule & Supporting-Provider Status Control)

- **Chose:**
  1. Interpret *"after the slot's scheduled time has passed"* (Goal 4) as the **scheduled start time** (`now_clinic > scheduled_dt`) rather than `scheduled_dt + duration_mins`.
  2. Allow **supporting providers** on an appointment's care team (`can_access_appointment`) to update appointment status and cancel (with a mandatory reason) alongside the primary provider and front desk.
  3. Allow soft-archiving (`is_archived`) on both open and booked records while re-running provider/room collision checks on restore and logging `slot_archived` / `slot_restored` events whenever a record has booking history.
- **Rejected:** Waiting until the end of a 45–60 minute visit window before front desk can record a no-show, or forcing a secondary clinician treating a patient to ask front desk to click `Completed`.
- **Why:** In real clinic operations, a patient who has not arrived past the scheduled start time can be marked `no_show` immediately so front desk can backfill the room, and a secondary specialist actively participating in a visit needs to record check-in/completion transitions cleanly in the audit log.