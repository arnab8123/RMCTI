# Tuition Institute Management System

A full-stack tuition/coaching institute management system using HTML5, CSS3, Vanilla JavaScript, Python REST APIs, and MySQL. It follows the supplied specification for three separate role portals and keeps the frontend framework-free. 

## Portals
- Admin: teachers, students, classes/allocation, fee structures, payment collection, receipts, audit history.
- Teacher: dashboard, assigned students/classes, homework, classwork.
- Student: dashboard, weekly routine, homework, classwork, assigned teacher, read-only fee history.

## Stack
- Frontend: HTML5 + CSS3 + Vanilla JavaScript
- Backend: Flask REST API
- Database: MySQL
- Auth: JWT access tokens with bcrypt password hashes

## Project structure

```text
tuition-management-system/
├── frontend/
│   ├── admin/
│   ├── teacher/
│   ├── student/
│   ├── css/
│   └── js/
├── backend/
├── database/database.sql
├── scripts/seed_admin.py
├── requirements.txt
├── .env.example
└── README.md
```

## 1. Requirements
Python 3.11+ is recommended. Install MySQL 8.x or a compatible MySQL server.

## 2. Create the database

```bash
mysql -u root -p < database/database.sql
```

The schema creates the `tuition_management` database and the required tables, indexes, foreign keys, unique constraints, status fields, timestamps, and audit records.

## 3. Configure environment variables

```bash
cp .env.example .env
```

Set the MySQL username/password and a strong `SECRET_KEY` in `.env`. Never commit `.env` with real credentials.

Profile photos are served through authenticated API paths. For deployments that previously exposed R2 objects through a public domain, disable public bucket access in Cloudflare R2; the app now stores and serves new R2 uploads through authenticated endpoints only. For multi-instance deployments, configure `RATELIMIT_STORAGE_URI` to a shared Redis service; the default in-process limiter is suitable only for the current single-worker setup.

## 4. Install backend dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Windows PowerShell use `.venv\\Scripts\\Activate.ps1`.

## 5. Create the first admin

```bash
python scripts/seed_admin.py
```

The script prompts for the admin name, username and password. The password is bcrypt-hashed before storage.

## 6. Apply/update the database schema

For an existing RMCTI database, run the idempotent migration once after installing an updated project:

```bash
python scripts/migrate.py
```

It creates any missing tables without deleting existing student, teacher, class, fee, receipt, attendance, complaint, or audit data. A fresh database can still be created directly from `database/database.sql`.

## 7. Start the API

From the project root:

```bash
python -m backend.app
```

The API listens on `http://127.0.0.1:5000` by default. Health check: `GET /health`.

## 8. Serve the frontend

Because the frontend calls the REST API from a browser, serve it through a local HTTP server rather than `file://`:

```bash
cd frontend
python -m http.server 5500
```

Open `http://127.0.0.1:5500/login.html`.

## Authentication flow
1. Login at `login.html`.
2. The backend validates the account and returns a JWT.
3. The server sets the access token in an `HttpOnly`, `SameSite=Lax` cookie; browser JavaScript cannot read the token.
4. State-changing API requests send the paired CSRF token in `X-CSRF-TOKEN`.
5. The backend checks the authenticated user and required role for every protected route.
6. A teacher is limited to their assigned classes/students and cannot access admin endpoints.
7. A student is limited to their own routine, homework, classwork, teacher information, and fee information.

## Dark mode
`frontend/css/variables.css` contains the central CSS variable system. The frontend detects the browser color preference on first load, then stores any manual theme choice in `localStorage`. The same variables are used for light/dark UI surfaces, text, borders, status badges and controls.

## Fee workflow
1. Admin creates a fee structure for a class.
2. The monthly fee becomes a calculated due amount for enrolled students.
3. Admin searches the student; the payment form automatically selects the student's oldest unpaid due month.
4. A payment is recorded only once for a student/month and the payment amount is validated against the applicable fee structure.
5. A receipt record is generated and the same receipt design is shown immediately with Download JPEG and Print actions.
6. Students can see the resulting PAID/DUE status and receipt number but cannot make payments.

## Date and time standard
All displayed dates use `dd/mm/yyyy`. Stored timestamps are presented in Indian Standard Time (IST / Asia/Kolkata).

## Historical records
Teacher and student unregister operations use inactive status and deactivate active allocations instead of destroying the underlying records. Class deletion is intentionally different: an admin's Delete Class action permanently removes the class and its class-owned allocations, fee structures, homework, classwork, and attendance records, so that deleted classes no longer appear anywhere.

## API groups
- `/api/auth/*`
- `/api/admin/dashboard`
- `/api/teachers*`
- `/api/students*`
- `/api/classes*`
- `/api/teacher-classes*`
- `/api/fee-structures*`
- `/api/fees*`
- `/api/receipts*`
- `/api/teacher/*`
- `/api/homework*`
- `/api/classwork*`
- `/api/student/*`
- `/api/audit-logs`

## Security notes
- Passwords are never stored in plaintext.
- ORM queries are used instead of raw SQL for application operations.
- JSON error responses intentionally avoid exposing internal database/Python tracebacks.
- Server-side role checks are authoritative; client-side page checks are only a navigation convenience.
- Form inputs are validated in the API and user-generated text is HTML-escaped when rendered.

## Current implementation scope
The supplied specification focuses its detailed workflow on routines/class schedules rather than defining a separate attendance schema or attendance screens. Therefore this implementation includes scheduling/routines but does not invent an attendance workflow that was not specified.

## Attendance history fix
The attendance-history endpoint was fixed so the SQLAlchemy `Subject` object is read using `.name` instead of dictionary-style `["name"]`. This resolves the HTTP 500 / "Subject object is not subscriptable" error when clicking **See Attendance**.

## Enquiry system
The public Contact form submits to `POST /api/enquiries`. Admins can open **Enquire** from the admin sidebar or the **New Enquiries** dashboard card to read and update submitted messages. The `enquiries` table is created by the application bootstrap when missing, and `python scripts/migrate.py` can be run explicitly for an existing database.

## Render deployment
This project now serves both the frontend and Flask API from the same web service. Deploy it as a **Render Web Service** (Python), not as a standalone static site.

Build command:
```bash
pip install -r requirements.txt
```

Start command:
```bash
gunicorn backend.app:app
```

Health check path:
```text
/health
```

Set `APP_ENV=production`, strong random `SECRET_KEY` and `JWT_SECRET_KEY` values of at least 32 characters, and your MySQL environment variables in Render. The app refuses to start in production if either secret is missing or too short. Because the frontend and API share the same origin, the public enquiry form posts to the correct production API without requiring a hard-coded localhost URL.


## Website Contact → Admin Enquire flow

The public landing page `frontend/index.html` sends the form fields `name`, `phone`, and `message` to:

```text
POST /api/public/enquiries
```

Flask saves that exact record in the MySQL table:

```text
enquiries
```

The admin dashboard and `frontend/admin/enquiries.html` read from the same table through:

```text
GET /api/admin/enquiries
```

Admin status/note updates use:

```text
PUT /api/admin/enquiries/<id>
```

The older `/api/enquiries` POST/GET/PUT routes remain available for compatibility.

To verify the table and preserve existing records:

```bash
python scripts/migrate.py
```

Then submit a test message from the landing page and open **Admin → Enquire**. The name, phone, message, timestamp, and status shown there come from the same `enquiries` database row.


## Persistent photo storage
Uploaded teacher and student profile photos are stored in the `photo_assets` MySQL table and served through the authenticated `/api/uploads/photos/<filename>` endpoint. Existing legacy disk uploads remain readable through that same protected endpoint.

## Production deployment and photo migration

- Keep `.env` local only; Render secrets belong in Render Environment Variables.
- Render runs `python scripts/migrate.py` during the build before Gunicorn starts.
- The Flask app does not run schema migrations during worker startup.
- Existing MySQL/Aiven photos can be migrated once with `python scripts/migrate_photos.py`. The script keeps `photo_assets` unchanged as a rollback copy.

## Security, database and performance hardening

The production configuration now includes:

- 30-minute JWT access tokens by default, with server-side JWT revocation on logout.
- Authorization based on the current database user role/status instead of trusting a stale role claim in the JWT.
- Login and public-enquiry rate limits through Flask-Limiter.
- A 3 MB global request-body limit and 2 MB image upload limit.
- Security response headers and HSTS when requests are served over HTTPS.
- SQL-side search and bounded result sets for high-traffic list endpoints to avoid loading unbounded tables into Python.
- Additional schedule conflict checks for teachers, courses and rooms.
- Gunicorn request timeout reduced to 60 seconds and keep-alive enabled.

### Render environment recommendations

Set a long random `SECRET_KEY` and preferably a separate long random `JWT_SECRET_KEY`.

For one Render instance, the default `RATELIMIT_STORAGE_URI=memory://` works. If the service is scaled to multiple instances, configure a shared Redis storage URI so rate limits are shared across instances.



## Notice Board file migration
Run `database/add_notice_attachments.sql` once on the hosted MySQL database before using Admin → Attach File. Maximum attachment size is 10 MB.

## Production performance/security notes
- Do not commit `.env`; use Render environment variables for secrets.
- Run `database/add_performance_indexes.sql` once on the Aiven/MySQL production database.
- The fee/dashboard endpoints use bulk balance calculation to avoid per-student N+1 queries.
- Schedule reschedules are occurrence-based and can target any future date.


### File attachment repair
For an existing Aiven/MySQL database, run `database/fix_file_attachments.sql` once. It repairs older notice-attachment schemas and ensures the classwork attachment table exists. The application accepts teacher classwork files up to 15 MB per file; Flask is configured with a 20 MB request limit so the documented upload size is not rejected before the route runs.



### Required Render environment variable
Optional:


### Existing uploaded files
After the new deployment has run `scripts/migrate.py`, run the one-time migration from the project root:

```bash
```


### Fee discount
Admin → Collect Fee now has **Discount / Fee Waiver**. The server records the discount separately from cash/UPI/bank payment. The student's balance is reduced by `payment + discount`, while collection reports continue to count only actual money collected.


## RMCTI AI Assistant configuration

The admin AI now uses the server-side Google Gemini API when `GEMINI_API_KEY` is configured. Gemini interprets natural-language requests, conversation context, and follow-ups, while RMCTI's local admin/database tool router remains authoritative for reads and changes. Mutating actions still require the existing confirmation flow.

Set these environment variables in Render (never in frontend code):
- `GEMINI_API_KEY` — your Google AI Studio Gemini API key
- `GEMINI_MODEL` — defaults to `gemini-2.5-flash-lite`

Without `GEMINI_API_KEY`, the existing deterministic RMCTI assistant still works for its supported commands.


### Recent improvements (2026-10-10)
- Extra classes can be scheduled for any future date, including later today. For same-day entries, choose a start time later than the current India time.
- Admin can permanently delete complaints and enquiries. Records older than 10 days are purged automatically during API traffic (the free Render service does not provide a continuously running background scheduler).
- While a visitor has the site open in a visible tab, the browser requests `/health` every 3 minutes to reduce idle spin-down. Render's free service can still sleep after the site is closed or apply platform-level limits; keeping it available 24/7 is not guaranteed on the free plan. A scheduled external ping would also be subject to Render's limits and should not be used to bypass them.
- The Gemini assistant uses `GEMINI_API_KEY` and `GEMINI_MODEL` on the backend only. Add the key in Render → Environment; never place it in frontend JavaScript or commit it to Git. Commands that change fees, schedules, or records remain subject to server validation and confirmation.


## AI Assistant (Admin → ✦ AI Assistant)

A real Gemini-powered assistant for the admin portal. The admin types in plain words
(English, Hinglish, typos and all) and the AI looks things up or does the work.

Examples: *"give me all teachers"*, *"who hasn't paid this month?"*, *"Rahul Das paid 500"*,
*"mark Priya paid in full"*, *"register student Ananya Roy phone 98xxxxxx in Class 10"*,
*"move Class 10 Maths tomorrow to 6 pm"*, *"change Class 9 fee to 900 from November"*.

### Setup
1. Create a key in Google AI Studio and put it in `.env` / your host's environment as `GEMINI_API_KEY`.
2. Restart the server. The AI page shows **Gemini connected** when the key works.
3. No new Python packages are required. On Render use `gunicorn ... --timeout 60`.

### How it works
- **Function calling:** Gemini chooses from ~30 typed tools (students, teachers, courses, fees, attendance,
  schedules, receipts, complaints, enquiries). Names are matched fuzzily (typos OK); near-identical IDs and
  phone numbers are never guessed.
- **Same rules as the UI:** every read/write calls the existing `/api` routes with the admin's own token, so
  validation, fee rules and audit history are identical and the AI can never do more than the admin UI can.
- **Confirm before risky actions:** fee collection/discounts, fee changes, deletions, removals and schedule
  changes show a Confirm card first. Confirmations are signed, expire after 15 minutes, are single-use, and a
  payment is refused if the balance changed since it was prepared (no double payments).
  Set `AI_CONFIRM_RISKY=0` to run them immediately.
- **Privacy:** student/teacher data needed to answer a question is sent to Google's Gemini API. Aadhaar numbers
  and photos are never sent. Use a paid Gemini tier if your policy requires that prompts are not used for
  product improvement.
- Text written by students/public (complaints, enquiries) is treated as untrusted data, not instructions.

### Tests (no database or network needed)
```bash
python -m unittest discover -s tests -t .
node tests/ai-markdown.test.js
```


## Cloudflare R2 object storage and student saved work

Configure `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_BUCKET_NAME` in Render (and locally in `.env`). Run `python scripts/migrate.py` against the existing MySQL database; the deployment build already does this. New uploads are served through authenticated app endpoints and do not publish an R2 URL. Disable public access on any existing R2 bucket/domain to revoke older direct links. For deployments with multiple app instances, set `RATELIMIT_STORAGE_URI` to a shared Redis service so rate-limit counters are shared.

The Admin sidebar includes **All Files**, a searchable file inventory. Student accounts have **Save Work** for notes and file attachments. Notice files, classwork, saved work, profile photos, and official documents use private R2 storage. General attachments accept source files such as Python and Java, and the official document form accepts PDF, JPG, and PNG. The deployment repository holds the app source.

After the schema migration and app update, run `python scripts/migrate_uploads_to_r2.py` to count legacy files. Run `python scripts/migrate_uploads_to_r2.py --apply` with the production database and private bucket configured to copy existing database files and supported Cloudinary attachments in batches. Rerun until the counts reach zero. The command also retries pending R2 deletions from the official document list.
