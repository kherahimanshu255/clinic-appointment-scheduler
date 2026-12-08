# AI Collaboration & Prompt Log — ClinicFlow

## 1. Collaboration Approach
AI (Gemini) was used as an **iterative pair-programming and architectural review partner** across five scoped sessions, while all environment setup, Supabase database provisioning, local execution, multi-account manual QA, Git version control, and Render cloud deployment were executed and verified directly by the developer.

Rather than requesting the entire application in a single unstructured prompt, the build was paced into **five sequential vertical slices**—verifying database schema, RBAC boundaries, state-machine edge cases, analytics, and deployment one step at a time before moving forward.

---

## 2. Session-by-Session Steering & Outcome Log

### Session 1–2: Scoped Vertical Slices & Availability Collision Logic
* **Monolithic Architecture & Incremental Session Pacing:**
  * *Steering Focus:* Requested a phased, session-by-session implementation using FastAPI, SQLAlchemy, PostgreSQL (Supabase), and server-rendered Jinja2 templates—starting with database schema, `bcrypt` authentication, signed HTTP-only cookies, and role-based access control.
  * *Outcome:* Built the 5-table relational schema (`users`, `appointments`, `appointment_supporting_providers`, `visit_notes`, `audit_logs`) and server-side FastAPI dependencies (`get_current_user`, `require_front_desk`) enforcing RBAC on every route.
* **Availability Slots, Overlap Detection & Bulk Generator:**
  * *Steering Focus:* Directed implementation of slot management (`app/routers/slots.py`) with time-overlap collision detection, soft archiving with restore, a front-desk recurring weekday bulk generator showing created vs. skipped slots, and a single-day CSV schedule export.
  * *Outcome:* Built `has_time_collision()`, bulk slot generation with conflict reporting, and `StreamingResponse` CSV downloads, verified locally across both `front_desk` and `provider` accounts.

### Session 3: Clinical Lifecycle, Security Review & QA Edge-Case Fixes
* **Booking Dropdown Same-Day Past-Slot Filter:**
  * *Prompt:* *"While testing the booking flow locally, earlier time slots on the current day are still showing up in the open-slot dropdown. Please update `app/routers/appointments.py` so both past dates and earlier hours today are excluded, and provide the full updated file."*
  * *Outcome:* Updated the `open_slots` query in `app/routers/appointments.py` to check both `today_clinic` and `current_time_clinic` (`CLINIC_TZ = UTC+5:30`), removing expired same-day slots from the booking dropdown.
* **Authentication Enumeration Security Check:**
  * *Prompt:* *"Whenever I put on the wrong password or email at login, it shows invalid email or password. It does not exactly tell that whether email is wrong or password is wrong. Do you think this is a safety feature or we should change it to specificity?"*
  * *Outcome:* Confirmed that returning an identical generic `401` response prevents OWASP account enumeration attacks and retained the behavior.
* **Cross-Session Progress Audit:**
  * *Prompt:* *"Please go through the entire chat from startup, provide me summary of what we have done, and then we will move to session four."*
  * *Outcome:* Audited completed `Goals 1–9`, verified clean Git milestones, and locked in existing state-machine and care-team invariants before starting dashboard analytics.

### Session 4–5: Dashboard Analytics & Idempotent Startup Seeding
* **Role-Scoped Executive Dashboard & 24h/1h Alerts:**
  * *Steering Focus:* Directed implementation of `/dashboard` with role-scoped KPIs, today's status and provider breakdowns, an 8-week Chart.js no-show rate trend, and urgent (`≤ 1h`) vs. upcoming (`1–24h`) alert banners for unconfirmed appointments.
  * *Outcome:* Created `app/routers/dashboard.py` and `app/templates/dashboard.html` with zero-division protection and role-scoped visibility rules.
* **Idempotent Startup Seeding (`seed_demo_data()`):**
  * *Steering Focus:* Evaluated the architectural advantages of invoking `seed_demo_data()` automatically on startup in `app/main.py` versus manual CLI execution, then requested the updated `app/main.py` implementation.
  * *Outcome:* Wired the idempotent startup hook into `app/main.py` so fresh PostgreSQL environments automatically populate with 8-week history and `24h`/`1h` alert scenarios on boot without duplicating records on restart.

---

## 3. Summary of Where Human Oversight Directed the Build
1. **Pacing & Regression Control:** Enforced strict session gates—testing every route across `desk@clinic.com`, `dr.sharma@clinic.com`, and `dr.nair@clinic.com` and committing working milestones to Git before introducing new features.
2. **Catching Real-World Scheduling Bugs:** Identified same-day past slots in the booking UI and verified care-team permission boundaries (`primary` vs. `supporting` providers) through hands-on cross-account testing.
3. **Production Deployment & Environment Hygiene:** Managed `.env` secret isolation, Supabase IPv4 connection pooling (`pooler.supabase.com`), and Render cloud deployment (`clinic-appointment-scheduler-gnks.onrender.com`).