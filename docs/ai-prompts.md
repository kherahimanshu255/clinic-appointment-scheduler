# AI prompts

I used Gemini in one long chat (and Claude for the final repository audit), split into sessions. I did the setup, local runs, Git commits, Render deploy and all testing myself, logging in as `desk@clinic.com`, `dr.sharma@clinic.com` and `dr.nair@clinic.com`. Prompts are trimmed from what I actually typed (many were dictated, so the wording is rough).

## Session 1: Choosing the stack

### Prompt

> My preferred stack would be Python plus FastAPI maybe, you might suggest. Please reason using the LLM council method and do not just agree with me of whatever I say.

Then, after the AI's reply:

> We will go with FastAPI + PostgreSQL + HTML using HTMX and Tailwind.

### What I got

A critique of my preferred stack and a recommendation of FastAPI + Jinja2 + HTMX + Tailwind on Supabase PostgreSQL as one Render service, avoiding a separate frontend and CORS.

### What I corrected

I did not accept the first answer unchallenged: I asked for the trade-offs, then chose the stack myself and kept the build to the 10 core goals, committing per feature.

## Session 2: Slot management

### Prompt

> I archived two slots and upon toggling the show archived, they are not showing and I can't restore them.

### What I got

A slots page where the archived toggle did nothing until the filter button was clicked.

### What I corrected

I got a replacement `slots.html` that submits on toggle, then tested archive and restore as both front desk and a provider.

## Session 3: Appointments and cross-account QA

### Prompt

> I logged in both as Arjun Sharma and Meena Nair, and both of them can actually remove [...] Meena Nair as a supporting provider on one of the Dr. Arjun Sharma's appointments. Is this allowed or should be allowed? [...] on the past appointment, I booked, confirmed, checked in, and completed it [...] and then I was able to book it again in another patient's name.

### What I got

A list of the bugs and expected behaviours from my test run. Care-team removal had no permission check.

### What I corrected

I committed the first version, then fixed it in a separate commit: only front desk or the primary provider can add or remove teammates, and a supporting provider can only remove themselves.

### Prompt

> Does the secondary or additional provider, for example, Meena Nair here, can add herself into the appointment of other primary provider?

### What I got

Confirmation that invites were also unrestricted.

### What I corrected

I restricted adding as well, in `appointments.py` and in the buttons shown in `appointment_detail.html`.

### Prompt

> I logged in from front desk and the past slots are still in the appointments page drop down menu.

### What I got

A first fix that only filtered by date, so earlier hours today still appeared.

### What I corrected

I asked for the full `appointments.py` again. The second version compares date and start time in IST, and I re-tested as front desk. I then reported that earlier slots of the same day were gone.

### Prompt

> Whenever I put on the wrong password or email at login, it shows invalid email or password [...] Do you think this is a safety feature or we should change it to specificity?

### What I got

An explanation that identical errors prevent account enumeration.

### What I corrected

I kept the generic message and identical 401 response.

## Session 5: Seeding and deployment

### Prompt

> What's the advantage of this optional extra safety that we [...] render [...] automatically from the saved main.py file instead of rendering it from Supabase?

### What I got

An explanation that calling `seed_demo_data()` in `main.py` makes a fresh database populate itself on boot, instead of relying on someone running the seed script by hand.

### What I corrected

I adopted idempotent seeding in `main.py`, asked for the full updated file, and checked it on the deployed Render link.

## Session 6: Stretch goals and audit

### Prompt

> In creating new slots, I can still create past slots, but then fixing that appointment in that new slot for new patients, that past slot is not available as we fixed earlier.

### What I got

Agreement that this was a gap: `/appointments` hid past slots but `/slots` still allowed creating them.

### What I corrected

I got full `slots.py` and `slots.html` with a server-side past-time guard for create, edit and bulk generate, then re-tested all three.

### Prompt (via Claude)

> I have added all the starter instruction files and via git ingest the entire repository of my final project. I want you to audit the code and documentation line by line so that it matches the starter instructions, every technicality and every documentation detail.

### What I got

A line-by-line audit from Claude comparing the repository code and schema against the starter instructions and documentation, flagging discrepancies in state transitions, collision checks, alert visibility, pagination/CSV/auth edge cases, and documentation alignment.

### What I corrected

Addressed state-transition, bulk/edit validation, care-team and archive/restore checks, waitlist matching, alert/export visibility, login timing, and query/security hygiene from the first audit, plus atomic slot booking and server-side past-slot blocking on booking from the second audit.

Documentation & audit alignment: Reconciled mismatches across README.md, SUBMISSION.md, docs/ai-prompts.md, docs/architecture.md, docs/decisions.md, and docs/schema.md to match the code and record the fixes concisely.
