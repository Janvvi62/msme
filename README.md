# MSME Raksha Full-stack Prototype (Milestone 4)

This build serves the existing MSME Raksha multi-module HTML frontend from Flask and connects invoice CRUD to SQLite. Registration/login/session handling are from the backend starter. The profile and document checklist still use browser localStorage in this milestone.

## Windows / VS Code setup
1. Extract the ZIP and open this folder in VS Code.
2. Terminal > New Terminal.
3. `py -m venv .venv`
4. PowerShell: `\.venv\Scripts\Activate.ps1` (if blocked: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, then activate). CMD: `.venv\Scripts\activate.bat`.
5. `python -m pip install -r requirements.txt`
6. Set a session secret in PowerShell: `$env:MSME_RAKSHA_SECRET = [guid]::NewGuid().ToString()`. (Keep it private; use a stable secret in deployments.)
7. `python app.py`
8. Visit http://127.0.0.1:5000/register, create a demo account, then the full app opens.

## What is connected
- Register/login/logout; password hashes in SQLite.
- Invoice list/create/delete and paid/unpaid toggle through authenticated API.
- API requires session and CSRF token for mutations. Invoice ownership enforced by user_id.
- Existing calculator, legal-awareness, reminder letter, CSV summary, checklist and profile UI remain.

## Data notes
- Database: `msme_raksha.db` created beside app.py. Back it up before deleting or changing schema.
- Invoices are server-side. Profile/checklist are still local to each browser. Legacy backup restore is not designed to import server invoice records yet.
- This is a local classroom prototype. Do not deploy publicly as-is; set a strong secret, turn off debug mode, use HTTPS, review CSRF/authentication, backups, access controls and privacy before deployment.
- No AI feature is used by the application.

## Quick test
1. Register User A; add invoice `TEST-01`; refresh; it should remain.
2. Toggle payment status and verify dashboard/tracker.
3. Delete it.
4. Register User B in a private browser window; User A's invoice must not appear.
5. Try duplicate invoice number for one account; should reject.
6. CSV export should reflect currently loaded database invoices.

## Milestone: account-based business profile and document checklist

The profile and dispute-document checklist are now stored in SQLite instead of browser localStorage. New tables are created automatically when the app starts:

- `business_profiles`: one profile per user (`user_id` is the primary key).
- `document_checklist`: one completion state per checklist item and user (composite primary key).

New authenticated API routes:

- `GET /api/profile` and `PUT /api/profile`
- `GET /api/checklist` and `PUT /api/checklist`

All writes require the session CSRF token in `X-CSRF-Token`. Each query is scoped to the logged-in `user_id`.

### Test this milestone

1. Log in and open **My Business**. Save a business name, owner name and type.
2. Open **Documents** and tick two checklist items.
3. Refresh the page and confirm both remain selected/saved.
4. Log out and create/log in to a second account. Confirm its profile and checklist are independent.
5. Return to the first account and download a full JSON backup. Check that it includes `profile` and `checklist`.
6. Restore that backup and confirm profile, checklist and invoices are recovered.

### Important deployment note

This is a local college prototype. Set a strong `MSME_RAKSHA_SECRET` environment variable before running, do not use Flask debug mode on a public server, use HTTPS in deployment, and do not store unnecessary sensitive identity information. The optional Udyam field is user-entered and is not verified by this application.

## Payment reminder history (added 3 Dec 2026)

The `payment_reminders` table records reminders manually sent by the logged-in business. Each entry is tied to both the user and an invoice. The module records stage (First/Second/Final), method (Email/Phone/WhatsApp/Letter/In person), date sent, message, buyer response and promised payment date. It does not send messages automatically.

In the app, open **Reminder History**. Select an invoice, fill the reminder details and save. Add the buyer's response and promised date in the history table, then select **Save response**. Deleting an invoice also deletes its reminder history through the database foreign key cascade.

API routes: `GET /api/reminders`, `POST /api/reminders`, `PATCH /api/reminders/<id>`, and `DELETE /api/reminders/<id>`. All require login, CSRF validation and enforce current-user ownership.

## Administrator panel (added in this version)

The application supports a separate `admin` role. Normal self-registration always creates a `business` account; users cannot select the admin role in the registration form.

After activating the virtual environment and installing requirements, create the first administrator from the project folder:

```powershell
$env:MSME_RAKSHA_SECRET = [guid]::NewGuid().ToString()
flask --app app create-admin
```

Enter an email and a password of at least 12 characters when prompted. The password is hashed. Then run `python app.py` and sign in through the normal login page. Admin users are redirected to `/admin`.

The admin panel shows aggregate platform counts and limited business registration metadata. It intentionally does not expose invoice numbers, buyer details, payment notes, or reminder messages. This is a student-project administrative overview, not a government dashboard. Keep the secret key stable across restarts by setting a persistent environment variable for local development; never use the development fallback secret in deployment.
