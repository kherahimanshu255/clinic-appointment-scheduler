# Database Schema & Data Integrity — ClinicFlow

## 1. Entity-Relationship Overview

```text
┌───────────────────────────┐       1:N (primary)       ┌──────────────────────────────────┐
│ users                     │─────────────────────────▶│ appointments                     │
│───────────────────────────│                           │──────────────────────────────────│
│ id (PK)                   │       M:N (care team)     │ id (PK)                          │
│ name                      │◀──────┐           ┌─────▶│ provider_id (FK → users.id)     │
│ email (UNIQUE, INDEX)     │       │           │       │ slot_date (INDEX)                │
│ password_hash             │  ┌────┴───────────┴────┐  │ start_time                       │
│ role ('front_desk'|'prov')│  │ appointment_        │  │ duration_mins                    │
│ specialty                 │  │ supporting_         │  │ status (INDEX)                   │
│ created_at                │  │ providers           │  │ patient_name (INDEX)             │
└───────┬───────────┬───────┘  │─────────────────────│  │ patient_contact                  │
        │           │          │ appointment_id (PK) │  │ cancel_reason                    │
        │           │          │ provider_id (PK)    │  │ is_archived (BOOL)               │
        │           │          └─────────────────────┘  │ created_at / updated_at          │
        │           │                                   └────────┬────────────────┬────────┘
        │           │                                            │ 1:N            │ 1:N
        │           │ 1:N (author)                               ▼                ▼
        │           └──────────────────────────────▶┌───────────────────┐ ┌──────────────────┐
        │                                            │ visit_notes       │ │ audit_logs       │
        │                                            │───────────────────│ │──────────────────│
        │                                            │ id (PK)           │ │ id (PK)          │
        │ 1:N (actor)                                │ appointment_id(FK)│ │ appointment_id(FK)│
        └──────────────────────────────────────────▶│ author_id (FK)    │ │ actor_id (FK)    │
                                                     │ content           │ │ event_type       │
                                                     │ created_at        │ │ old_value        │
                                                     │ updated_at        │ │ new_value        │
                                                     └───────────────────┘ │ details          │
                                                                           │ created_at       │
                                                                           └──────────────────┘
```

---

## 2. Table Definitions & Column Specifications

### 2.1 `users`
Stores authenticated clinical staff (`front_desk` administrators and medical `provider` clinicians).

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `INDEX` | Surrogate primary key. |
| `name` | `VARCHAR(120)` | `NOT NULL` | Display name (e.g., `Priya Verma`, `Dr. Arjun Sharma`). |
| `email` | `VARCHAR(150)` | `UNIQUE`, `NOT NULL`, `INDEX` | Login identifier; normalized to lowercase on lookup. |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` | Salted `bcrypt` hash (plaintext passwords are never stored). |
| `role` | `VARCHAR(30)` | `NOT NULL` | Application RBAC role: `'front_desk'` or `'provider'`. |
| `specialty` | `VARCHAR(100)` | `NULLABLE` | Clinical specialty for providers (e.g., `Physical Therapy`, `Dentistry`); `NULL` for front desk. |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | UTC account creation timestamp. |

---

### 2.2 `appointments` (Unified Slot & Appointment Lifecycle Table)
Represents **both** unbooked availability windows (`status = 'open'`) and booked clinical visits (`requested`, `confirmed`, `checked_in`, `completed`, `no_show`, `cancelled`) within a single entity.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `INDEX` | Surrogate primary key. |
| `provider_id` | `INTEGER` | `FK → users.id`, `NOT NULL`, `INDEX` | Primary scheduling provider assigned to this slot/visit. |
| `slot_date` | `DATE` | `NOT NULL`, `INDEX` | Calendar date of the slot/visit in clinic local date. |
| `start_time` | `TIME` | `NOT NULL` | Start time (`HH:MM`) on `slot_date`. |
| `duration_mins` | `INTEGER` | `NOT NULL`, `DEFAULT 30` | Visit duration in minutes (`15`, `20`, `30`, `45`, `60`, etc.). |
| `status` | `VARCHAR(30)` | `NOT NULL`, `DEFAULT 'open'`, `INDEX` | Current lifecycle state (`open`, `requested`, `confirmed`, `checked_in`, `completed`, `no_show`, `cancelled`). |
| `patient_name` | `VARCHAR(150)` | `NULLABLE`, `INDEX` | `NULL` while `status = 'open'`; required upon booking (`open → requested`). |
| `patient_contact` | `VARCHAR(120)` | `NULLABLE` | Phone number or email captured at booking for confirmation follow-ups. |
| `cancel_reason` | `TEXT` | `NULLABLE` | Mandatory explanation persisted when transitioning into `cancelled`. |
| `is_archived` | `BOOLEAN` | `NOT NULL`, `DEFAULT FALSE` | Soft-delete flag; preserves historical notes and audit logs while hiding from active views. |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | UTC timestamp when slot was generated. |
| `updated_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP`, `ON UPDATE` | UTC timestamp of most recent mutation. |

---

### 2.3 `appointment_supporting_providers` (Care Team Join Table)
Many-to-many association table linking secondary/supporting clinicians to an appointment without altering the primary `appointments.provider_id`.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `appointment_id` | `INTEGER` | `PRIMARY KEY`, `FK → appointments.id (ON DELETE CASCADE)` | Target appointment. |
| `provider_id` | `INTEGER` | `PRIMARY KEY`, `FK → users.id (ON DELETE CASCADE)` | Supporting provider added to the care team. |

* **Composite Primary Key `(appointment_id, provider_id)`:** Prevents the same provider from being added twice to the same appointment at the database level.

---

### 2.4 `visit_notes`
Stores clinical observations written by providers assigned to an appointment.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `INDEX` | Surrogate primary key. |
| `appointment_id` | `INTEGER` | `FK → appointments.id (ON DELETE CASCADE)`, `NOT NULL`, `INDEX` | Parent appointment. |
| `author_id` | `INTEGER` | `FK → users.id`, `NOT NULL` | Provider who authored the note (enforces author-only editing). |
| `content` | `TEXT` | `NOT NULL` | Clinical observation body. |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | UTC timestamp when note was created (orders notes chronologically). |
| `updated_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP`, `ON UPDATE` | UTC timestamp when note was last edited by its author. |

---

### 2.5 `audit_logs` (Append-Only Event History)
Immutable historical ledger capturing every state transition and clinical assignment change on an appointment.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `INDEX` | Monotonically increasing event sequence ID. |
| `appointment_id` | `INTEGER` | `FK → appointments.id (ON DELETE CASCADE)`, `NOT NULL`, `INDEX` | Appointment on which the event occurred. |
| `actor_id` | `INTEGER` | `FK → users.id`, `NOT NULL` | Authenticated user (`front_desk` or `provider`) who triggered the action. |
| `event_type` | `VARCHAR(50)` | `NOT NULL` | Event discriminator (`status_change`, `cancelled`, `provider_reassigned`, `care_team_added`, `care_team_removed`, `note_added`). |
| `old_value` | `VARCHAR(150)` | `NULLABLE` | Previous status or previous primary/removed provider name. |
| `new_value` | `VARCHAR(150)` | `NULLABLE` | New status or newly assigned primary/supporting provider name. |
| `details` | `TEXT` | `NULLABLE` | Human-readable context (e.g., patient booked, mandatory cancellation reason). |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | Immutable UTC event timestamp. |

---

## 3. Domain Invariants & State Machine Rules
1. **Strict Status Transitions (`ALLOWED_TRANSITIONS`):**
   * `open → requested` (via booking)
   * `requested → confirmed | cancelled`
   * `confirmed → checked_in | cancelled | no_show`
   * `checked_in → completed`
   * `completed`, `no_show`, and `cancelled` are **terminal states** (`[]`).
2. **Temporal No-Show Guard:** Transitioning `confirmed → no_show` is rejected unless `now(CLINIC_TZ) > combine(slot_date, start_time, CLINIC_TZ)`.
3. **Mandatory Cancellation Reason & Cutoff:** Transitioning to `cancelled` is rejected from `checked_in` or `completed`, and rejected if `cancel_reason.strip()` is empty.
4. **Time-Overlap Collision Invariant:** For any `provider_id` and `slot_date`, no two active (`is_archived == False` and `status != 'cancelled'`) records may satisfy:
   $$\text{existing\_start\_min} < \text{new\_end\_min} \quad \land \quad \text{existing\_end\_min} > \text{new\_start\_min}$$
5. **Slot Edit Lock:** Once an `appointments` record leaves `status == 'open'`, its date, start time, duration, and primary provider cannot be altered via the slot editor (primary provider changes must go through the audited `/reassign` workflow).

---

## 4. Indexing & Query Optimization Strategy
* **Search & Filtering (`GET /appointments`):** Indexed columns on `provider_id`, `slot_date`, `status`, and `patient_name` accelerate multi-criteria filtering, case-insensitive `ILIKE` searches, `ORDER BY` sorting, and `LIMIT/OFFSET` pagination directly inside PostgreSQL.
* **N+1 Query Prevention:** Detail and list queries use SQLAlchemy `joinedload(...)` and `lazy="selectin"` on `provider`, `supporting_providers`, `notes.author`, and `audit_logs.actor` so rendering a 10-row table or full audit timeline executes in a constant number of SQL round-trips.
* **Dashboard Aggregations (`GET /dashboard`):** Queries filter by `slot_date` ranges (`today_clinic`, `now + 24h`, and `first_monday..today_clinic` for the 8-week trend), leveraging the `slot_date` and `status` indexes.

---

## 5. Key Schema Design Tradeoff: Single-Table Slot + Appointment vs. Two Separate Tables
* **Chosen Design:** A single `appointments` table where an available slot begins as `status = 'open'` (`patient_name = NULL`) and transitions in-place to `status = 'requested'` upon booking.
* **Why This Won:**
  1. **Unified Audit History:** The `audit_logs` foreign key (`appointment_id`) captures the entire lifecycle on a single ID—from `open → requested` booking through check-in and completion—without stitching logs across two tables.
  2. **Simplified Collision Detection:** `has_time_collision()` queries one table (`appointments`) instead of unioning `slots` and `appointments`, eliminating any possibility of double-booking a window.
  3. **Tradeoff Accepted:** Nullable patient columns (`patient_name`, `patient_contact`) exist on `open` rows, which is cleanly enforced by application validation requiring `patient_name` whenever `status != 'open'`.