"""WebAuthn/passkey authentication for AgriMind (fingerprint, face, or device PIN)."""
import json
import os
import sqlite3
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

passkeys = Blueprint("passkeys", __name__)
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join("instance", "agrimind.db"))


def _db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def _rp_id():
    return os.environ.get("WEBAUTHN_RP_ID", request.host.split(":")[0].lower())


def _origin():
    configured = os.environ.get("WEBAUTHN_ORIGIN", "").strip().rstrip("/")
    return configured or request.host_url.rstrip("/")


def init_passkeys(app):
    with _db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS passkey_credentials (
                credential_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                public_key BLOB NOT NULL,
                sign_count INTEGER NOT NULL DEFAULT 0,
                transports TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)
    app.register_blueprint(passkeys)


@passkeys.post("/passkeys/register/options")
def register_options():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify(error="Please log in first."), 401

    with _db() as con:
        user = con.execute("SELECT id,name,email FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
        existing = con.execute("SELECT credential_id FROM passkey_credentials WHERE user_id=?", (user_id,)).fetchall()
    if not user:
        return jsonify(error="Account not found."), 404

    options = generate_registration_options(
        rp_id=_rp_id(),
        rp_name="AgriMind",
        user_id=str(user["id"]).encode("utf-8"),
        user_name=user["email"],
        user_display_name=user["name"],
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(row["credential_id"])) for row in existing],
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    session["passkey_register_challenge"] = bytes_to_base64url(options.challenge)
    return jsonify(json.loads(options_to_json(options)))


@passkeys.post("/passkeys/register/verify")
def register_verify():
    user_id = session.get("user_id")
    challenge = session.pop("passkey_register_challenge", None)
    credential = request.get_json(silent=True)
    if not user_id or not challenge or not credential:
        return jsonify(error="Registration expired. Please try again."), 400
    try:
        verification = verify_registration_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(challenge),
            expected_rp_id=_rp_id(),
            expected_origin=_origin(),
            require_user_verification=True,
        )
        credential_id = bytes_to_base64url(verification.credential_id)
        transports = credential.get("response", {}).get("transports", [])
        with _db() as con:
            con.execute(
                """INSERT OR REPLACE INTO passkey_credentials
                   (credential_id,user_id,public_key,sign_count,transports,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (credential_id, user_id, verification.credential_public_key,
                 verification.sign_count, json.dumps(transports),
                 datetime.now(timezone.utc).isoformat()),
            )
        return jsonify(success=True, message="Passkey registered on this device.")
    except Exception:
        app_logger = __import__("logging").getLogger(__name__)
        app_logger.exception("Passkey registration verification failed")
        return jsonify(error="Fingerprint/passkey registration failed. Please try again."), 400


@passkeys.post("/passkeys/login/options")
def login_options():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    if not email:
        return jsonify(error="Enter your email address first."), 400

    with _db() as con:
        user = con.execute("SELECT id FROM users WHERE email=? AND active=1", (email,)).fetchone()
        credentials = con.execute(
            "SELECT credential_id FROM passkey_credentials WHERE user_id=?",
            (user["id"],) if user else (-1,),
        ).fetchall()
    if not user or not credentials:
        return jsonify(error="No passkey is registered for this account. Use your password to log in first."), 404

    options = generate_authentication_options(
        rp_id=_rp_id(),
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(row["credential_id"]))
            for row in credentials
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    session["passkey_login_challenge"] = bytes_to_base64url(options.challenge)
    session["passkey_login_user_id"] = user["id"]
    return jsonify(json.loads(options_to_json(options)))


@passkeys.post("/passkeys/login/verify")
def login_verify():
    challenge = session.pop("passkey_login_challenge", None)
    user_id = session.pop("passkey_login_user_id", None)
    credential = request.get_json(silent=True)
    if not challenge or not user_id or not credential:
        return jsonify(error="Login challenge expired. Please try again."), 400

    credential_id = credential.get("id", "")
    with _db() as con:
        stored = con.execute(
            """SELECT p.*,u.name,u.email,u.role,u.active
               FROM passkey_credentials p JOIN users u ON u.id=p.user_id
               WHERE p.credential_id=? AND p.user_id=?""",
            (credential_id, user_id),
        ).fetchone()
    if not stored or not stored["active"]:
        return jsonify(error="This passkey is not available for the account."), 401

    try:
        verification = verify_authentication_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(challenge),
            expected_rp_id=_rp_id(),
            expected_origin=_origin(),
            credential_public_key=stored["public_key"],
            credential_current_sign_count=stored["sign_count"],
            require_user_verification=True,
        )
        with _db() as con:
            con.execute(
                "UPDATE passkey_credentials SET sign_count=? WHERE credential_id=?",
                (verification.new_sign_count, credential_id),
            )
        session.clear()
        session["user_id"] = stored["user_id"]
        session["name"] = stored["name"]
        session["role"] = stored["role"]
        destination = "/admin" if stored["role"] == "admin" else "/my-account"
        return jsonify(success=True, redirect=destination)
    except Exception:
        __import__("logging").getLogger(__name__).exception("Passkey login verification failed")
        return jsonify(error="Fingerprint/passkey verification failed."), 401
