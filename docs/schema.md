# Schema

## Table by table: what columns and types does each one have?

The PostgreSQL database consists of **6 tables** defined in `app/models.py` (with incremental columns verified idempotently at startup in `app/main.py`):

### 1. `users`
Stores front-desk administrators and clinical providers.

| Column | Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, indexed | Auto-incrementing user ID |
| `name` | `VARCHAR(120)` | `NOT NULL` | Full display name (e.g., `Dr. Arjun Sharma`) |
| `email` | `VARCHAR(150)` | `UNIQUE`, `NOT NULL`, indexed | Login identifier |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` | `bcrypt` hash generated via `passlib` |
| `role` | `VARCHAR(20)` | `NOT NULL` | `'front_desk'` or `'provider'` |
| `specialty` | `VARCHAR(100)` | `NULLABLE` | Clinical specialty (e.g., `Physical Therapy`, `Dentistry`); `NULL` for front desk |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | Python default `utcnow` | `datetime.now(timezone.utc)` |

### 2. `appointments`
Single unified table representing both unbooked availability slots (`status = 'open'`) and booked patient appointments (`requested`, `confirmed`, `checked_in`, `completed`, `no_show`, `cancelled`).

| Column | Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, indexed | Auto-incrementing slot/appointment ID |
| `provider_id` | `INTEGER` | `FOREIGN KEY → users.id`, `NOT NULL`, indexed | Primary / scheduling clinician |
| `slot_date` | `DATE` | `NOT NULL`, indexed | Clinic date (`IST`) |
| `start_time` | `TIME` | `NOT NULL` | Scheduled start time |
| `visit_type` | `VARCHAR(60)` | `NULLABLE`, default `'Initial Consultation'` | Visit category tied to default durations |
| `room_name` | `VARCHAR(60)` | `NULLABLE` | Assigned exam room or equipment bay (from `CLINIC_ROOMS` in `slots.py`) |
| `duration_mins` | `INTEGER` | `NOT NULL`, default `30` | Slot length in minutes (`15`, `30`, `45`, `60`, etc.) |
| `is_archived` | `BOOLEAN` | `NOT NULL`, default `FALSE` | Soft-archive flag hiding slots from active scheduling without destroying history |
| `patient_name` | `VARCHAR(150)` | `NULLABLE`, indexed | Patient full name (`NULL` while `status == 'open'`) |
| `patient_contact` | `VARCHAR(100)` | `NULLABLE` | Patient phone or email (`NULL` while `status == 'open'`) |
| `status` | `VARCHAR(20)` | `NOT NULL`, default `'open'`, indexed | `'open'`, `'requested'`, `'confirmed'`, `'checked_in'`, `'completed'`, `'no_show'`, or `'cancelled'` |
| `cancel_reason` | `TEXT` | `NULLABLE` | Mandatory explanation recorded when `status == 'cancelled'` |
| `alert_dismissed_at` | `TIMESTAMP WITH TIME ZONE` | `NULLABLE` | Timestamp when front desk dismissed the 24h unconfirmed alert (overridden within `<= 1h` of start time) |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | Python default `utcnow` | Slot creation timestamp |

### 3. `appointment_supporting_providers`
Association join table linking secondary care-team clinicians to appointments.

| Column | Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `appointment_id` | `INTEGER` | `PRIMARY KEY`, `FOREIGN KEY → appointments.id (ON DELETE CASCADE)` | Target appointment |
| `provider_id` | `INTEGER` | `PRIMARY KEY`, `FOREIGN KEY → users.id (ON DELETE CASCADE)` | Supporting clinician |

### 4. `visit_notes`
Chronological free-text clinical observations authored by care-team providers during or after a visit.

| Column | Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, indexed | Auto-incrementing note ID |
| `appointment_id` | `INTEGER` | `FOREIGN KEY → appointments.id (ON DELETE CASCADE)`, `NOT NULL` | Parent appointment |
| `author_id` | `INTEGER` | `FOREIGN KEY → users.id`, `NOT NULL` | Provider who wrote the note (only this user may edit it) |
| `content` | `TEXT` | `NOT NULL` | Clinical note body |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | Python default `utcnow` | Original creation timestamp (used for chronological ordering) |
| `updated_at` | `TIMESTAMP WITH TIME ZONE` | Python default `utcnow`, `onupdate=utcnow` | Initialized to creation time and updated on edits (`updated_at > created_at` marks edited notes) |

### 5. `audit_logs`
Append-only immutable history ledger tracking every state transition, cancellation, provider/room reassignment, care-team change, archive/restore action, and visit note addition/edit.

| Column | Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, indexed | Auto-incrementing audit event ID |
| `appointment_id` | `INTEGER` | `FOREIGN KEY → appointments.id (ON DELETE CASCADE)`, `NOT NULL`, indexed | Parent appointment |
| `actor_id` | `INTEGER` | `FOREIGN KEY → users.id`, `NOT NULL` | User who performed the action |
| `event_type` | `VARCHAR(50)` | `NOT NULL` | Event type (`status_change`, `cancelled`, `provider_reassigned`, `room_assigned`, `care_team_added`, `care_team_removed`, `note_added`, `note_edited`, `slot_archived`, `slot_restored`) |
| `old_value` | `VARCHAR(100)` | `NULLABLE` | Prior value (e.g., previous status, provider name, or room) |
| `new_value` | `VARCHAR(100)` | `NULLABLE` | New value after the change |
| `details` | `TEXT` | `NULLABLE` | Human-readable summary (including mandatory `cancel_reason` on cancellations and prior text on note edits) |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | Python default `utcnow` | Immutable event timestamp |

### 6. `waitlist_entries`
Stores patients waiting for openings on fully booked dates, supporting automatic matching against open slots and 1-click backfill when an appointment is cancelled.

| Column | Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, indexed | Auto-incrementing waitlist entry ID |
| `patient_name` | `VARCHAR(150)` | `NOT NULL` | Waitlisted patient's name |
| `patient_contact` | `VARCHAR(100)` | `NULLABLE` | Patient phone or email |
| `preferred_date` | `DATE` | `NOT NULL`, indexed | Target clinic date requested by the patient |
| `provider_id` | `INTEGER` | `FOREIGN KEY → users.id`, `NULLABLE`, indexed | Optional preferred clinician (`NULL` means any available provider) |
| `visit_type` | `VARCHAR(60)` | `NOT NULL`, default `'Initial Consultation'` | Requested visit category |
| `notes` | `TEXT` | `NULLABLE` | Scheduling preferences or urgency notes |
| `status` | `VARCHAR(20)` | `NOT NULL`, default `'waiting'`, indexed | `'waiting'`, `'fulfilled'`, or `'removed'` |
| `fulfilled_appointment_id` | `INTEGER` | `FOREIGN KEY → appointments.id (ON DELETE SET NULL)`, `NULLABLE` | Links to the slot/appointment used to fulfill this waitlist entry |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | Python default `utcnow` | Queue arrival timestamp (ordered FIFO) |

---

## Which relationships are one-to-many, and which are many-to-many?

### One-to-Many (`1:N`) Relationships
- **`users` → `appointments` (`1:N`):** One primary provider owns many availability slots and scheduled appointments (`appointments.provider_id`).
- **`appointments` → `visit_notes` (`1:N`):** One appointment has many chronological visit notes (`visit_notes.appointment_id`).
- **`users` → `visit_notes` (`1:N`):** One clinician authors many visit notes (`visit_notes.author_id`).
- **`appointments` → `audit_logs` (`1:N`):** One appointment accumulates an ordered timeline of many immutable audit events (`audit_logs.appointment_id`).
- **`users` → `audit_logs` (`1:N`):** One staff member triggers many logged actions (`audit_logs.actor_id`).
- **`users` → `waitlist_entries` (`1:N`, optional):** One provider may be requested across many waitlist entries (`waitlist_entries.provider_id`, nullable for "any provider").
- **`appointments` → `waitlist_entries` (`1:N`, optional):** An appointment slot can satisfy a fulfilled waitlist entry (`waitlist_entries.fulfilled_appointment_id`).

### Many-to-Many (`M:N`) Relationships
- **`appointments` ↔ `users` (Supporting Care Team) via `appointment_supporting_providers`:** An appointment has one primary scheduling provider (`appointments.provider_id`), plus any number of secondary supporting providers via the composite primary key `(appointment_id, provider_id)` on `appointment_supporting_providers`. Conversely, any provider can serve as a supporting clinician across any number of appointments.

---

## Which constraints are enforced by the database, and which by application code — and why did you draw the line there?

### Enforced by PostgreSQL (Database Layer)
- **Entity & Referential Integrity:** Primary keys, composite primary key `(appointment_id, provider_id)` preventing duplicate care-team assignments, `UNIQUE` index on `users.email`, `NOT NULL` constraints on mandatory columns, and `FOREIGN KEY` constraints (`ON DELETE CASCADE` on child join/note/audit rows; `ON DELETE SET NULL` on `waitlist_entries.fulfilled_appointment_id`).
- **Query Performance Indexes:** B-tree indexes on `provider_id`, `slot_date`, `status`, `patient_name`, `preferred_date`, and `email` so server-side filtering and dashboard aggregations stay fast.

### Enforced by FastAPI / Python (Application Layer)
- **Lifecycle State Machine (`ALLOWED_TRANSITIONS`):** Rejects direct `open -> requested` transitions via `/status` (requiring the `/appointments/book` flow), permits `requested -> confirmed -> checked_in -> completed`, `confirmed -> no_show`, and pre-check-in `-> cancelled`.
- **Temporal Clinic Guards (`IST`):** Rejecting `no_show` before `scheduled_dt`, hiding past same-day open slots from booking/waitlist matching, and keeping urgent/overdue unconfirmed alerts visible inside `<= 60` minutes even if a 24h alert was previously dismissed.
- **Dual-Resource Time-Interval Overlap Detection (`has_time_collision` & `has_room_collision`):** Checks `[start_min, end_min)` interval intersections for both the primary provider and assigned room/equipment across single creation, editing, restore, bulk generation, provider/room reassignment, and waitlist backfill.
- **Role-Based & Author-Only Ownership:** Enforcing `front_desk` vs. `provider` privileges, `note.author_id == user.id` on note edits, mandatory non-empty `cancel_reason`, and immutability of `audit_logs` (logging note edits rather than overwriting history silently, with zero `PUT`/`PATCH`/`DELETE` routes).

### Why the Line Was Drawn There
1. **Context-Dependent Rules Require Runtime State:** Whether a status move is legal depends on the current `IST` clock (`now_clinic > scheduled_dt`), whether a slot is still `open`, and who is making the request (`actor.role` and `actor.id`). Expressing stateful transitions and descriptive user error messages in Python keeps business rules centralized, readable, and easy to audit.
2. **Database Portability & Rapid Iteration:** Keeping interval collision checks in Python avoided PostgreSQL-specific `tsrange` + `btree_gist` extension setup during development while still letting PostgreSQL guarantee relational foreign-key and uniqueness invariants.

---

## What did you deliberately denormalise?

1. **Patient Identity Embedded Directly on `appointments` and `waitlist_entries`:**
   - Rather than creating a separate `patients` master table with `patient_id` foreign keys, `patient_name` and `patient_contact` are stored directly on `appointments` and `waitlist_entries`.
   - **Trade-off:** Avoids patient deduplication, date-of-birth matching, and patient-profile CRUD screens while keeping slot booking and waitlist backfill atomic single-table updates.
2. **Visit Types and Clinic Rooms Stored as Strings (`visit_type`, `room_name`):**
   - Instead of separate `visit_types` and `rooms` lookup tables, canonical lists (`VISIT_TYPE_DEFAULTS` and `CLINIC_ROOMS`) live in `app/routers/slots.py` and persist as string labels on `appointments` and `waitlist_entries`.
   - **Trade-off:** Eliminates extra `JOIN`s on every schedule, day-sheet, and CSV render while keeping historical visit/room labels intact even if clinic room lists change later.
3. **Human-Readable Snapshots in `audit_logs` (`old_value`, `new_value`, `details`):**
   - Audit rows store formatted text snapshots (such as provider names, room names, cancellation reasons, and previous note text) alongside `actor_id`, rather than normalizing event payloads into polymorphic detail tables.
   - **Trade-off:** Guarantees the immutable timeline renders chronologically in one query without complex joins and preserves exact historical context.

---

## What would break first if this had 100x the data?

At 100x scale (e.g., ~500,000+ appointments, ~1,000,000+ audit log rows, and dozens of concurrent front-desk clerks), three bottlenecks would surface first:

1. **Concurrency Race Condition in Application-Level Collision Checks (`slots.py` & `appointments.py`):**
   - `has_time_collision()` and `has_room_collision()` query matching same-day appointments in Python before committing. Under high concurrent load, two clerks booking or backfilling the exact same provider/room window simultaneously could both pass the read check before either commits.
   - **Fix at Scale:** Add a PostgreSQL `EXCLUDE USING gist` constraint on `(provider_id, tstzrange(...))` and `(room_name, tstzrange(...))` or acquire row-level locks (`SELECT ... FOR UPDATE`) inside booking and backfill transactions.
2. **Leading-Wildcard `ILIKE '%query%'` & `OFFSET` Pagination (`appointments.py`):**
   - `Appointment.patient_name.ilike(f"%{q}%")` cannot use a standard B-tree index and degrades into a sequential table scan as `appointments` grows into hundreds of thousands of rows, while deep `OFFSET` pages slow down.
   - **Fix at Scale:** Enable PostgreSQL `pg_trgm` with a `GIN (patient_name gin_trgm_ops)` index and switch deep pagination to keyset/cursor pagination on `(slot_date, start_time, id)`.
3. **In-Memory Python Aggregation for the 8-Week No-Show Chart (`dashboard.py`):**
   - `dashboard.py` currently fetches all `completed` and `no_show` rows over the past 8 weeks into Python memory to bucket weekly rates. At 100x volume across a large multi-site clinic, transferring tens of thousands of ORM objects per dashboard load would spike latency and memory.
   - **Fix at Scale:** Push aggregation into PostgreSQL using `DATE_TRUNC('week', slot_date)` with conditional `COUNT(*) FILTER (WHERE status = 'no_show')` so the database returns just 8 pre-aggregated summary rows.