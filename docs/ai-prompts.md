# AI Collaboration & Prompt Log — ClinicFlow

## 1. Collaboration Approach
AI (Gemini) was used as an **iterative pair-programming and architectural review partner** across five scoped sessions, while all environment setup, Supabase PostgreSQL provisioning, local execution, multi-account manual QA (`desk@clinic.com`, `dr.sharma@clinic.com`, `dr.nair@clinic.com`), Git version control, and Render cloud deployment were executed and verified directly.

Rather than requesting the entire application in a single unstructured prompt, the build was paced into **five sequential vertical slices**—verifying database schema, RBAC boundaries, state-machine edge cases, analytics, and deployment before advancing to the next milestone.

---

## 2. Session-by-Session Prompt & Outcome Log

### Session 1: Stack Selection, Schema & Authentication Foundation
* **Role & Stack Tradeoff Analysis:**
  * *Prompt:* *"Evaluate Python + FastAPI + PostgreSQL with server-rendered HTML (Jinja2, HTMX, Tailwind) versus a split SPA architecture for a 12-hour clinic scheduling build, weighing both transactional backend requirements and API engineering best practices."*
  * *Outcome:* Adopted a modular FastAPI + SQLAlchemy + Jinja2 monolith connected to Supabase PostgreSQL (`users`, `appointments`, `appointment_supporting_providers`, `visit_notes`, `audit_logs`), avoiding CORS and dual-deployment overhead while keeping all RBAC, `bcrypt` authentication, signed HTTP-only cookies, and state validation strictly on the server.

### Session 2: Availability Slots, Collision Logic & CSV Export
* **Slot Lifecycle, Bulk Generation & CSV Streaming:**
  * *Prompt:* *"Implement slot management in `app/routers/slots.py` with minute-level time-overlap collision detection, edit locking once booked, soft archiving with restore, a front-desk recurring weekday bulk generator reporting created vs. skipped slots, and a single-day `.csv` schedule export."*
  * *Outcome:* Built `has_time_collision()` using `[start_min, end_min)` interval math, server-enforced provider isolation (`403` if a provider attempts to create/edit/archive another provider's slot), bulk generation conflict reports, and memory-streamed CSV downloads.
* **Archived Slots Filter UX Fix:**
  * *Prompt:* *"Toggling the `Show Archived` checkbox in `slots.html` does not reveal archived slots until clicking Filter manually—update the template so archived slots appear immediately on toggle."*
  * *Outcome:* Added `onchange="this.form.submit()"` to the filter controls in `app/templates/slots.html` and verified archive/restore behavior across both roles.

### Session 3: Clinical Lifecycle, Security Review & QA Edge-Case Fixes
* **Booking, State Machine, Care Team, Notes & Immutable Audit Trail:**
  * *Prompt:* *"Build `app/routers/appointments.py` supporting single-record slot booking (`open → requested`), strict `ALLOWED_TRANSITIONS` validation (`no_show` blocked until scheduled start time passes in IST; `cancelled` blocked after `checked_in` and requiring a reason), many-to-many care-team assignments, author-only visit notes, append-only `audit_logs`, and server-side search/filter/sort/pagination."*
  * *Outcome:* Implemented the complete clinical workflow and verified server-side enforcement across all three demo accounts.
* **Authentication Enumeration Security Check:**
  * *Prompt:* *"When entering an invalid email or password at `/login`, the app returns a generic `'Invalid email or password'` message rather than specifying which field failed—verify whether this should remain generic as a security control."*
  * *Outcome:* Confirmed that returning an identical `401` error for unknown emails and wrong passwords prevents OWASP account enumeration attacks and retained the behavior.
* **Care-Team Permission Boundaries (QA Catch):**
  * *Prompt:* *"During cross-account testing between Dr. Sharma (primary) and Dr. Nair (supporting), verify whether a supporting provider should be able to remove teammates or invite third parties onto another primary provider's appointment, and restrict care-team invites and removals accordingly."*
  * *Outcome:* Tightened `add_supporting_provider` and `remove_supporting_provider` in `app/routers/appointments.py` (and matching UI controls in `appointment_detail.html`) so only `front_desk` or the primary scheduling provider (`appt.provider_id == user.id`) can add or remove teammates, while supporting providers can only remove themselves (`provider_id == user.id`).
* **Booking Dropdown Same-Day Past-Slot Filter (QA Catch):**
  * *Prompt:* *"During local testing on `/appointments`, earlier time slots on the current day are still appearing in the booking dropdown even after filtering `slot_date >= today_clinic`. Update `app/routers/appointments.py` so only strictly future dates and future hours today (in IST) are selectable."*
  * *Outcome:* Updated the `open_slots` query in `list_appointments` to check `slot_date > today_clinic OR (slot_date == today_clinic AND start_time > current_time_clinic)` using `CLINIC_TZ = UTC+5:30`.

### Session 4–5: Executive Dashboard, Scope Prioritization & Startup Seeding
* **Role-Scoped Dashboard & 24h/1h Unconfirmed Alerts:**
  * *Prompt:* *"Build `app/routers/dashboard.py` and `dashboard.html` so front-desk users see clinic-wide KPIs, status/provider breakdowns, an 8-week weekly no-show trend chart, and `≤ 1h` urgent / `≤ 24h` upcoming unconfirmed alert banners, while providers see metrics scoped to appointments where they are primary or supporting."*
  * *Outcome:* Implemented `_scope_query()` role filtering, zero-division-safe weekly no-show rate calculations in Chart.js, and 1-click confirmation forms on alert rows.
* **Release Prioritization & Idempotent Startup Seeding:**
  * *Prompt:* *"Evaluate whether to build optional stretch goals before deployment or lock in production deployment and documentation for the 10 core goals first, and analyze the tradeoffs of running an idempotent `seed_demo_data()` hook during `app/main.py` startup versus manual CLI seeding."*
  * *Outcome:* Deferred stretch goals to protect core reliability within the 12-hour budget, wired idempotent marker-checked seeding (`Aarav Kulkarni (Demo)`) into `app/main.py` so fresh PostgreSQL instances self-populate on boot without duplicating rows, and verified the live deployment on Render.

---

## 3. Summary of Where Human Oversight Directed the Build
1. **Incremental Pacing & Regression Gates:** Enforced strict session checkpoints—testing every route across `desk@clinic.com`, `dr.sharma@clinic.com`, and `dr.nair@clinic.com` and committing working milestones to Git before introducing new features.
2. **Catching Real-World Scheduling & RBAC Edge Cases:** Identified same-day past hours in the booking dropdown, archived-slot filter behavior, and supporting-provider removal/invite boundaries through hands-on cross-account testing.
3. **Production Deployment & Environment Hygiene:** Managed `.env` secret isolation, Supabase IPv4 connection pooling (`pooler.supabase.com`), and Render cloud configuration (`https://clinic-appointment-scheduler-gnks.onrender.com`).