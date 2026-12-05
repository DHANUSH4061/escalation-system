"""Escalation rules. All state lives in the database; nothing is cached in memory.

The rules are applied before every issue request, so no read or write can see
a stale state, even if the server was asleep when a deadline passed.
"""
from flask import current_app


def apply_escalations(db):
    threshold = current_app.config["SEVERITY_THRESHOLD"]
    timeout = f"-{current_app.config['TIMEOUT_MINUTES']} minutes"
    rules = (
        ("SEVERITY", "severity > ?", threshold),
        ("TIMEOUT", "created_at <= datetime('now', ?)", timeout),
    )
    total = 0
    with db:
        for reason, condition, value in rules:
            where = f"is_escalated = 0 AND status != 'RESOLVED' AND {condition}"
            db.execute(
                f"INSERT INTO issue_history (issue_id, action) "
                f"SELECT id, 'ESCALATED ({reason})' FROM issues WHERE {where}",
                (value,),
            )
            total += db.execute(
                f"UPDATE issues SET is_escalated = 1, escalation_reason = ?, "
                f"escalated_at = datetime('now'), updated_at = datetime('now') WHERE {where}",
                (reason, value),
            ).rowcount
    return total
