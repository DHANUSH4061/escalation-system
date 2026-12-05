import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

import auth
import issues
from db import close_db, get_db, init_db
from escalation import apply_escalations

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(
        JWT_SECRET=os.getenv("JWT_SECRET", ""),
        JWT_EXPIRES_MINUTES=int(os.getenv("JWT_EXPIRES_MINUTES", "120")),
        DATABASE_PATH=str(BASE / os.getenv("DATABASE_PATH", "escalation.db")),
        SEVERITY_THRESHOLD=int(os.getenv("ESCALATION_SEVERITY_THRESHOLD", "3")),
        TIMEOUT_MINUTES=int(os.getenv("ESCALATION_TIMEOUT_MINUTES", "60")),
        STAFF_INVITE_CODE=os.getenv("STAFF_INVITE_CODE", ""),
        CORS_ORIGIN=os.getenv("CORS_ORIGIN", "http://localhost:5500"),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    app.config.update(overrides or {})
    if len(app.config["JWT_SECRET"]) < 32:
        raise RuntimeError("Set JWT_SECRET (at least 32 characters) in backend/.env")

    init_db(app.config["DATABASE_PATH"])
    app.teardown_appcontext(close_db)
    app.register_blueprint(auth.bp)
    app.register_blueprint(issues.bp)

    @app.get("/api/health")
    def health():
        get_db().execute("SELECT 1")
        return jsonify(status="ok")

    @app.after_request
    def cors(response):
        if request.headers.get("Origin") == app.config["CORS_ORIGIN"]:
            response.headers["Access-Control-Allow-Origin"] = app.config["CORS_ORIGIN"]
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, OPTIONS"
            response.headers["Vary"] = "Origin"
        return response

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return jsonify(error=exc.description), exc.code

    @app.cli.command("escalate")
    def escalate_command():
        """Apply escalation rules now (can be run from a scheduler)."""
        print(f"Escalated {apply_escalations(get_db())} issue(s)")

    return app


if __name__ == "__main__":
    create_app().run(port=int(os.getenv("PORT", "5000")))
