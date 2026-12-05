# Conditional Escalation Management System (FSD-40)

## Project overview
Reporters raise issues with a severity from 1 to 5. Handlers work on them. An issue escalates
automatically when its severity exceeds a threshold or it stays unresolved too long.
Once escalated, only an Escalation Manager can resolve it.

## Tech stack
- Backend: Python, Flask
- Database: SQLite
- Auth: JWT (PyJWT), password hashing (Werkzeug)
- Config: environment variables (python-dotenv)
- Frontend: HTML, CSS, JavaScript (no build step)
- Tests: unittest

## User roles and permissions
| Action | REPORTER | HANDLER | ESCALATION_MANAGER |
|---|---|---|---|
| Register, log in | Yes | Yes | Yes |
| Raise issue | Yes | No | No |
| View issues | Own | Assigned to them | Escalated only |
| Update status | No | Assigned, not escalated | No |
| Resolve escalated issue | No | No | Yes |

## Rules
- Severity rule: `severity > ESCALATION_SEVERITY_THRESHOLD` (default 3, so 4 and 5 escalate).
- Time rule: unresolved for `ESCALATION_TIMEOUT_MINUTES` since creation (default 60).
- Rules run in the database before every issue request, so a handler cannot act after a deadline.
  `flask --app app escalate` applies them on demand.
- Status moves OPEN -> IN_PROGRESS -> RESOLVED, or OPEN -> RESOLVED. No going back.
- New issues go to the handler with the fewest active issues. If no handler exists yet,
  the first one to register receives them.
- Every change is recorded in `issue_history`.

## API endpoints
Send `Authorization: Bearer <token>` on everything except register, login and health.

| Method | Path | Role | Body |
|---|---|---|---|
| GET | /api/health | Public | |
| POST | /api/auth/register | Public | name, email, password, role, invite_code (staff, if configured) |
| POST | /api/auth/login | Public | email, password |
| GET | /api/auth/me | Any | |
| POST | /api/issues | REPORTER | title, description, severity |
| GET | /api/issues | Any (filtered by role) | |
| GET | /api/issues/{id} | Any (if visible), includes history | |
| PATCH | /api/issues/{id}/status | HANDLER | status |
| PATCH | /api/issues/{id}/resolve | ESCALATION_MANAGER | |

## Database schema
Full definition: `backend/schema.sql`.

- **users**: id, name, email (unique), password_hash, role, created_at
- **issues**: id, title, description, severity, status, reporter_id, handler_id, is_escalated,
  escalation_reason, escalated_at, resolved_by, resolved_at, created_at, updated_at
- **issue_history**: id, issue_id, actor_id (null = system), action, created_at

## Run locally
Needs Python 3.10 or newer.

Terminal 1 (backend):

    cd backend
    python -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp .env.example .env             # Windows: copy .env.example .env
    python -c "import secrets; print(secrets.token_hex(32))"
    # paste the output after JWT_SECRET= in .env
    python app.py

Terminal 2 (frontend):

    cd frontend
    python -m http.server 5500

Open http://localhost:5500 (use `localhost`, not `127.0.0.1`, to match CORS_ORIGIN).

Tests: `cd backend` then `python -m unittest discover -s tests`

To demo the time rule, set `ESCALATION_TIMEOUT_MINUTES=1` and restart the backend.

## Deployment
Backend on PythonAnywhere (keeps the SQLite file on disk):
1. Push this repository to GitHub, then in a PythonAnywhere Bash console: `git clone <repo-url> escalation`
2. `cd escalation/backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
3. `cp .env.example .env`, then set JWT_SECRET, STAFF_INVITE_CODE and CORS_ORIGIN
   (your frontend URL, no trailing slash).
4. Web tab: add a new web app, choose Manual configuration, match the Python version,
   and set the virtualenv to `/home/<user>/escalation/backend/.venv`.
5. Replace the WSGI file contents with:

        import sys
        sys.path.insert(0, "/home/<user>/escalation/backend")
        from app import create_app
        application = create_app()

6. Reload, then open `https://<user>.pythonanywhere.com/api/health`.

Frontend on Netlify:
1. Set the backend URL in `frontend/config.js`, commit and push.
2. Import the repository, leave the build command empty, set the publish directory to `frontend`.

Do not use a host with a temporary filesystem for SQLite: data is lost on restart.

## Live links
- Frontend: https://escalation-system.netlify.app
- Backend: https://dhanushroyyy.pythonanywhere.com
- Backend health check: https://dhanushroyyy.pythonanywhere.com/api/health
