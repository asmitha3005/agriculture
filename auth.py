import io
import os
import sqlite3
from datetime import datetime, timezone
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


auth = Blueprint("auth", __name__)
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join("instance", "agrimind.db"))


def db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_auth(app):
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS detections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                image BLOB NOT NULL,
                result TEXT NOT NULL,
                confidence INTEGER NOT NULL,
                soil_moisture INTEGER NOT NULL,
                pesticide TEXT,
                remedy_name TEXT,
                remedy_process TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)
        admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if admin_email and admin_password:
            existing = con.execute("SELECT id FROM users WHERE email=?", (admin_email,)).fetchone()
            if not existing:
                con.execute(
                    "INSERT INTO users(name,email,password_hash,role,active,created_at) VALUES(?,?,?,?,1,?)",
                    ("AgriMind Admin", admin_email, generate_password_hash(admin_password), "admin",
                     datetime.now(timezone.utc).isoformat())
                )
    app.register_blueprint(auth)

    @app.before_request
    def require_login():
        allowed = {"static", "auth.login", "auth.signup", "auth.logout", "health"}
        if request.endpoint in allowed or request.endpoint is None:
            return None
        user_id = session.get("user_id")
        if not user_id:
            if request.path.startswith("/chat") or request.path.startswith("/camera-detect"):
                return {"error": "Please log in first."}, 401
            return redirect(url_for("auth.login", next=request.path))
        with db() as con:
            user = con.execute("SELECT id, role, active FROM users WHERE id=?", (user_id,)).fetchone()
        if not user or not user["active"]:
            session.clear()
            return redirect(url_for("auth.login"))
        session["role"] = user["role"]
        if request.path.startswith("/admin") and user["role"] != "admin":
            abort(403)
        return None


def record_detection(user_id, filename, image_bytes, result):
    if not user_id:
        return
    with db() as con:
        con.execute("""
            INSERT INTO detections
            (user_id,filename,image,result,confidence,soil_moisture,pesticide,remedy_name,remedy_process,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)
        """, (
            user_id, (filename or "plant-image")[:180], sqlite3.Binary(image_bytes),
            str(result.get("result", "Unknown")), int(result.get("confidence", 0)),
            int(result.get("soil_moisture", 0)), result.get("pesticide", ""),
            result.get("remedy_name", ""), result.get("remedy_process", ""),
            datetime.now(timezone.utc).isoformat()
        ))


@auth.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with db() as con:
            user = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and user["active"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            destination = request.args.get("next")
            if destination and destination.startswith("/") and not destination.startswith("//"):
                return redirect(destination)
            return redirect(url_for("auth.admin_dashboard" if user["role"] == "admin" else "auth.user_dashboard"))
        flash("Invalid email or password, or your account is inactive.", "error")
    return render_template("login.html")


@auth.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if not name or not email or len(password) < 8:
            flash("Enter your name and email. Password must contain at least 8 characters.", "error")
        elif password != confirm:
            flash("Passwords do not match.", "error")
        else:
            try:
                with db() as con:
                    con.execute(
                        "INSERT INTO users(name,email,password_hash,role,active,created_at) VALUES(?,?,?,?,1,?)",
                        (name[:100], email, generate_password_hash(password), "user",
                         datetime.now(timezone.utc).isoformat())
                    )
                flash("Account created. Please log in.", "success")
                return redirect(url_for("auth.login"))
            except sqlite3.IntegrityError:
                flash("An account with this email already exists.", "error")
    return render_template("signup.html")


@auth.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@auth.route("/my-account")
def user_dashboard():
    with db() as con:
        records = con.execute(
            "SELECT id,filename,result,confidence,soil_moisture,created_at FROM detections WHERE user_id=? ORDER BY id DESC LIMIT 50",
            (session["user_id"],)
        ).fetchall()
    return render_template("user_dashboard.html", records=records)


@auth.route("/admin")
def admin_dashboard():
    with db() as con:
        users = con.execute(
            "SELECT id,name,email,role,active,created_at FROM users ORDER BY id DESC"
        ).fetchall()
        records = con.execute("""
            SELECT d.id,d.filename,d.result,d.confidence,d.soil_moisture,d.created_at,
                   u.name AS user_name,u.email AS user_email
            FROM detections d JOIN users u ON u.id=d.user_id
            ORDER BY d.id DESC LIMIT 200
        """).fetchall()
        total_detections = con.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
        total_users = con.execute("SELECT COUNT(*) FROM users WHERE role='user'").fetchone()[0]
    return render_template("admin_dashboard.html", users=users, records=records,
                           total_users=total_users, total_detections=total_detections)


@auth.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
def toggle_user(user_id):
    if user_id == session["user_id"]:
        flash("You cannot deactivate your own admin account.", "error")
    else:
        with db() as con:
            con.execute(
                "UPDATE users SET active=CASE active WHEN 1 THEN 0 ELSE 1 END WHERE id=? AND role='user'",
                (user_id,)
            )
        flash("User account status updated.", "success")
    return redirect(url_for("auth.admin_dashboard"))


@auth.route("/admin/detections/<int:detection_id>/image")
def admin_detection_image(detection_id):
    with db() as con:
        record = con.execute(
            "SELECT image,filename FROM detections WHERE id=?", (detection_id,)
        ).fetchone()
    if not record:
        abort(404)
    mimetype = "image/jpeg"
    filename = record["filename"].lower()
    if filename.endswith(".png"):
        mimetype = "image/png"
    elif filename.endswith(".webp"):
        mimetype = "image/webp"
    return send_file(io.BytesIO(record["image"]), mimetype=mimetype,
                     download_name=record["filename"], as_attachment=False)
