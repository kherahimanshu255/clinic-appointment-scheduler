# Architectural & Engineering Decisions Log — ClinicFlow

This document records the core technical, security, and product tradeoffs made while building ClinicFlow within a 12-hour window.

---

## Decision 1: Unified Single-Table Slot & Appointment Model (`appointments`)
* **Context:** A clinic creates open availability windows (`open`) that later get booked by patients (`requested → confirmed → checked_in → completed`).
* **Options Considered:**
  1. **Two separate tables (`slots` and `appointments`)** linked by `slot_id`.
  2. **Single unified `appointments` table** where an open slot starts with `status = 'open'` (`patient_name = NULL`) and updates in-place upon booking.
* **Decision:** Chosen **Option 2 (Single Unified Table)**.
* **Rationale & Tradeoffs:**
  * *Pros:* Keeps the entire audit trail (`audit_logs.appointment_id`) attached to one primary key from slot creation through completion; simplifies `has_time_collision()` to a single-table interval check; prevents orphaned or double-booked slots.
  * *Cons:* Patient fields (`patient_name`, `patient_contact`) must be nullable at the schema level while `status == 'open'`, requiring strict application-layer validation on `/appointments/book`.

---

## Decision 2: Server-Rendered Jinja2 Monolith vs. Split SPA + REST API
* **Context:** Needed full-stack authentication, RBAC, complex filtering/pagination, and interactive analytics within 12 hours.
* **Options Considered:**
  1. React/Next.js frontend + FastAPI JSON API.
  2. FastAPI + server-rendered Jinja2 templates + Tailwind CSS + Chart.js.
* **Decision:** Chosen **Option 2 (Server-Rendered Monolith)**.
* **Rationale & Tradeoffs:**
  * *Pros:* Eliminates CORS configuration, client-side token refresh plumbing, duplicate validation schemas, and multi-service deployment overhead; every POST-Redirect-GET cycle guarantees fresh server-authorized HTML.
  * *Cons:* Full-page reloads on form submissions instead of partial DOM swaps, which is acceptable for an internal clinic workflow and keeps state bugs near zero.

---

## Decision 3: Signed HTTP-Only Cookies (`itsdangerous`) Over JWTs in `localStorage`
* **Context:** Needed stateless session persistence across Render container restarts without managing a server-side Redis session store.
* **Options Considered:**
  1. Bearer JWTs stored in `localStorage`.
  2. HMAC-signed HTTP-only cookies (`clinic_session`) via `itsdangerous.URLSafeTimedSerializer`.
* **Decision:** Chosen **Option 2 (Signed HTTP-Only Cookies)**.
* **Rationale & Tradeoffs:**
  * *Pros:* `httponly=True` and `samesite="lax"` protect session tokens from XSS script reads (`document.cookie`) and CSRF cross-origin POSTs, while remaining completely stateless on the backend.
  * *Cons:* Individual sessions cannot be server-revoked before `max_age` without rotating `SECRET_KEY`, which is an acceptable tradeoff for a demo/internal clinic app.

---

## Decision 4: Generic Login Error Message (Preventing Account Enumeration)
* **Context:** When a user enters a wrong email or wrong password at `/login`, should the UI specify which field failed?
* **Options Considered:**
  1. Specific errors (`"Email not found"` vs. `"Incorrect password"`).
  2. Identical generic error (`"Invalid email or password"`) with HTTP `401` for both cases.
* **Decision:** Chosen **Option 2 (Generic `401` Response)**.
* **Rationale & Tradeoffs:**
  * *Pros:* Follows OWASP authentication guidelines by preventing attackers from enumerating valid staff emails before brute-forcing passwords.
  * *Cons:* Slightly less descriptive if a staff member mistypes their own email address.

---

## Decision 5: Granular Care-Team Permissions (Primary vs. Supporting Providers)
* **Context:** Multiple providers can collaborate on an appointment (`primary` + `supporting_providers`), and both need visibility and note-writing access.
* **Options Considered:**
  1. Any provider on the care team has full administrative control over the care team.
  2. Only `front_desk` or the **primary scheduling provider** (`appt.provider_id == user.id`) can add or remove other providers, while **supporting providers can only remove themselves** (`provider_id == user.id`).
* **Decision:** Chosen **Option 2 (Asymmetric Care-Team Permissions)**.
* **Rationale & Tradeoffs:**
  * *Pros:* Prevents a secondary specialist from inviting unauthorized third parties onto another doctor's visit or removing peer clinicians, while preserving autonomy to step off a care team.
  * *Cons:* Requires slightly more explicit conditional checks in both `appointments.py` and `appointment_detail.html`.

---

## Decision 6: Explicit Clinic Timezone (`CLINIC_TZ = UTC+5:30`) Normalization
* **Context:** Render cloud instances run in `UTC`, whereas clinic operations occur in `IST (UTC+5:30)`.
* **Options Considered:**
  1. Rely on naive server `datetime.now()`.
  2. Normalize all schedule checks (`no_show` clock guard, future-only booking dropdown, `≤ 1h` and `≤ 24h` alert windows) to `CLINIC_TZ = timezone(timedelta(hours=5, minutes=30))`.
* **Decision:** Chosen **Option 2 (Explicit Clinic Timezone)**.
* **Rationale & Tradeoffs:**
  * *Pros:* Prevents a 5.5-hour UTC drift from falsely blocking legitimate `no_show` markings or miscalculating urgent 1-hour alerts in production.
  * *Cons:* Currently hardcoded to `IST`; multi-region clinics would require a per-clinic `timezone` column in the database.

---

## Decision 7: Idempotent Startup Seeding (`seed_demo_data()` in `main.py`)
* **Context:** Reviewers evaluating the live deployment need immediate access to realistic 8-week no-show trends and active `24h`/`1h` alert banners without running manual CLI scripts.
* **Options Considered:**
  1. Require manual execution of `python -m app.seed`.
  2. Invoke an idempotent `seed_demo_data()` check during FastAPI startup (`app/main.py`).
* **Decision:** Chosen **Option 2 (Idempotent Startup Hook)**.
* **Rationale & Tradeoffs:**
  * *Pros:* Self-heals fresh PostgreSQL instances automatically on boot while checking marker records (`desk@clinic.com` and `Aarav Kulkarni (Demo)`) so subsequent restarts never duplicate rows.
  * *Cons:* Adds ~50ms to cold-start initialization while querying the marker row.