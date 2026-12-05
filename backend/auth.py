import re
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_db

ROLES = ("REPORTER", "HANDLER", "ESCALATION_MANAGER")
bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def error(message, code):
    return jsonify(error=message), code


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def text(data, key):
    value = data.get(key)
    return value.strip() if isinstance(value, str) else ""


def public_user(user):
    return {k: user[k] for k in ("id", "name", "email", "role")}


def make_token(user):
    expires = datetime.now(timezone.utc) + timedelta(minutes=current_app.config["JWT_EXPIRES_MINUTES"])
    return jwt.encode({"sub": str(user["id"]), "exp": expires},
                      current_app.config["JWT_SECRET"], algorithm="HS256")


def require_auth(*roles):
    """Verify the JWT, then check the role stored in the database."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            scheme, _, token = request.headers.get("Authorization", "").partition(" ")
            if scheme != "Bearer" or not token:
                return error("Authentication required", 401)
            try:
                payload = jwt.decode(token, current_app.config["JWT_SECRET"],
                                     algorithms=["HS256"], options={"require": ["exp", "sub"]})
            except jwt.PyJWTError:
                return error("Invalid or expired token", 401)
            user = get_db().execute("SELECT * FROM users WHERE id = ?", (payload["sub"],)).fetchone()
            if user is None:
                return error("User no longer exists", 401)
            if roles and user["role"] not in roles:
                return error("Your role is not allowed to do this", 403)
            g.user = user
            return view(*args, **kwargs)
        return wrapper
    return decorator


@bp.post("/register")
def register():
    data = body()
    name, email, role = text(data, "name"), text(data, "email").lower(), text(data, "role")
    password = data.get("password")
    if not name or len(name) > 80:
        return error("Name is required (max 80 characters)", 400)
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return error("A valid email is required", 400)
    if not isinstance(password, str) or len(password) < 8:
        return error("Password must be at least 8 characters", 400)
    if role not in ROLES:
        return error(f"Role must be one of {', '.join(ROLES)}", 400)
    code = current_app.config["STAFF_INVITE_CODE"]
    if role != "REPORTER" and code and data.get("invite_code") != code:
        return error("A valid staff invite code is required for this role", 403)

    db = get_db()
    try:
        with db:
            user_id = db.execute(
                "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                (name, email, generate_password_hash(password), role)).lastrowid
            if role == "HANDLER":
                # Pick up issues raised while no handler existed.
                db.execute("UPDATE issues SET handler_id = ? WHERE handler_id IS NULL "
                           "AND status != 'RESOLVED' AND is_escalated = 0", (user_id,))
    except sqlite3.IntegrityError:
        return error("Email is already registered", 409)
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return jsonify(token=make_token(user), user=public_user(user)), 201


@bp.post("/login")
def login():
    data = body()
    user = get_db().execute("SELECT * FROM users WHERE email = ?",
                            (text(data, "email").lower(),)).fetchone()
    password = data.get("password")
    if not user or not isinstance(password, str) or not check_password_hash(user["password_hash"], password):
        return error("Wrong email or password", 401)
    return jsonify(token=make_token(user), user=public_user(user))


@bp.get("/me")
@require_auth()
def me():
    return jsonify(user=public_user(g.user))
