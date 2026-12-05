from flask import Blueprint, g, jsonify

from auth import body, error, require_auth, text
from db import get_db
from escalation import apply_escalations

bp = Blueprint("issues", __name__, url_prefix="/api/issues")

TRANSITIONS = {"OPEN": ("IN_PROGRESS", "RESOLVED"), "IN_PROGRESS": ("RESOLVED",), "RESOLVED": ()}

SELECT = """
SELECT i.*, r.name AS reporter_name, h.name AS handler_name, m.name AS resolved_by_name
FROM issues i
JOIN users r ON r.id = i.reporter_id
LEFT JOIN users h ON h.id = i.handler_id
LEFT JOIN users m ON m.id = i.resolved_by
"""


@bp.before_request
def escalate_first():
    apply_escalations(get_db())


def serialize(row):
    issue = dict(row)
    issue["is_escalated"] = bool(issue["is_escalated"])
    return issue


def find(issue_id):
    return get_db().execute(SELECT + " WHERE i.id = ?", (issue_id,)).fetchone()


def can_view(issue):
    role, uid = g.user["role"], g.user["id"]
    if role == "REPORTER":
        return issue["reporter_id"] == uid
    if role == "HANDLER":
        return issue["handler_id"] == uid
    return bool(issue["is_escalated"])


def log(db, issue_id, action):
    db.execute("INSERT INTO issue_history (issue_id, actor_id, action) VALUES (?, ?, ?)",
               (issue_id, g.user["id"], action))


@bp.post("")
@require_auth("REPORTER")
def create_issue():
    data = body()
    title, description, severity = text(data, "title"), text(data, "description"), data.get("severity")
    if not title or len(title) > 150:
        return error("Title is required (max 150 characters)", 400)
    if not description or len(description) > 2000:
        return error("Description is required (max 2000 characters)", 400)
    if type(severity) is not int or not 1 <= severity <= 5:
        return error("Severity must be a whole number from 1 to 5", 400)

    db = get_db()
    with db:
        # Assign to the handler with the fewest unresolved, non-escalated issues.
        issue_id = db.execute(
            """INSERT INTO issues (title, description, severity, reporter_id, handler_id)
               VALUES (?, ?, ?, ?, (
                 SELECT u.id FROM users u
                 LEFT JOIN issues i ON i.handler_id = u.id
                      AND i.status != 'RESOLVED' AND i.is_escalated = 0
                 WHERE u.role = 'HANDLER'
                 GROUP BY u.id ORDER BY COUNT(i.id), u.id LIMIT 1))""",
            (title, description, severity, g.user["id"])).lastrowid
        log(db, issue_id, "CREATED")
    apply_escalations(db)
    return jsonify(issue=serialize(find(issue_id))), 201


@bp.get("")
@require_auth()
def list_issues():
    where = {"REPORTER": "i.reporter_id = ?", "HANDLER": "i.handler_id = ?",
             "ESCALATION_MANAGER": "i.is_escalated = 1"}[g.user["role"]]
    params = (g.user["id"],) if "?" in where else ()
    rows = get_db().execute(f"{SELECT} WHERE {where} ORDER BY i.id DESC", params).fetchall()
    return jsonify(issues=[serialize(r) for r in rows])


@bp.get("/<int:issue_id>")
@require_auth()
def get_issue(issue_id):
    issue = find(issue_id)
    if issue is None or not can_view(issue):
        return error("Issue not found", 404)
    history = get_db().execute(
        "SELECT h.action, h.created_at, COALESCE(u.name, 'System') AS actor FROM issue_history h "
        "LEFT JOIN users u ON u.id = h.actor_id WHERE h.issue_id = ? ORDER BY h.id", (issue_id,))
    return jsonify(issue=serialize(issue), history=[dict(h) for h in history])


@bp.patch("/<int:issue_id>/status")
@require_auth("HANDLER")
def update_status(issue_id):
    issue = find(issue_id)
    if issue is None or not can_view(issue):
        return error("Issue not found", 404)
    if issue["is_escalated"]:
        return error("Issue is escalated. Only an escalation manager can resolve it", 403)
    status = text(body(), "status")
    if status not in TRANSITIONS[issue["status"]]:
        return error(f"Cannot change status from {issue['status']} to {status or '(empty)'}", 409)

    db = get_db()
    done = status == "RESOLVED"
    with db:
        # The WHERE clause repeats the checks so a concurrent escalation cannot be bypassed.
        changed = db.execute(
            """UPDATE issues SET status = ?, updated_at = datetime('now'),
                 resolved_by = CASE WHEN ? THEN ? END,
                 resolved_at = CASE WHEN ? THEN datetime('now') END
               WHERE id = ? AND handler_id = ? AND is_escalated = 0 AND status = ?""",
            (status, done, g.user["id"], done, issue_id, g.user["id"], issue["status"])).rowcount
        if changed:
            log(db, issue_id, f"STATUS {status}")
    if not changed:
        return error("Issue changed while you were editing it. Refresh and try again", 409)
    return jsonify(issue=serialize(find(issue_id)))


@bp.patch("/<int:issue_id>/resolve")
@require_auth("ESCALATION_MANAGER")
def resolve_escalated(issue_id):
    issue = find(issue_id)
    if issue is None or not can_view(issue):
        return error("Escalated issue not found", 404)
    db = get_db()
    with db:
        changed = db.execute(
            """UPDATE issues SET status = 'RESOLVED', resolved_by = ?,
                 resolved_at = datetime('now'), updated_at = datetime('now')
               WHERE id = ? AND is_escalated = 1 AND status != 'RESOLVED'""",
            (g.user["id"], issue_id)).rowcount
        if changed:
            log(db, issue_id, "RESOLVED BY MANAGER")
    if not changed:
        return error("Issue is already resolved", 409)
    return jsonify(issue=serialize(find(issue_id)))
