# AgriMind authentication setup

This branch adds email/password signup and login, separate user/admin areas, account activation controls, and an admin view of uploaded plant images and detection history.

## Required deployment environment variables

Configure these in the hosting service's environment settings (never commit real values):

- `FLASK_SECRET_KEY`: a long random secret, at least 32 random bytes.
- `ADMIN_EMAIL`: email address for the first administrator.
- `ADMIN_PASSWORD`: a strong initial administrator password (at least 12 characters recommended).
- `GEMINI_API_KEY`: existing Gemini key used by the assistant.
- `DATABASE_PATH`: optional path to a persistent SQLite file, e.g. `/var/data/agrimind.db` when a persistent disk is mounted.

On first startup, the app creates the database tables and creates the administrator account if `ADMIN_EMAIL` and `ADMIN_PASSWORD` are configured. Public signup always creates a normal user; users cannot choose their own role. Remove or rotate the `ADMIN_PASSWORD` environment variable after the initial account has been created.

## Routes

- `/login` — login
- `/signup` — public user registration
- `/logout` — logout
- `/my-account` — user's detection history
- `/admin` — admin dashboard, user management, all detection records and uploaded images

## Important deployment note

SQLite data must be stored on persistent storage. If the hosting service uses an ephemeral filesystem, accounts and uploaded detection history may disappear on redeploy/restart. Mount a persistent disk and set `DATABASE_PATH` to a file on that disk before deploying.

The app now requires `FLASK_SECRET_KEY`; set it before starting the service. Existing users from before this authentication update are not automatically imported; create accounts through signup and configure the first admin using the environment variables above.


## Fingerprint / passkey login

AgriMind supports WebAuthn passkeys for users and administrators. After signing in with an existing password, open **My Account** or **Admin console** and choose **Set up fingerprint login**. The device will ask for its supported biometric or screen-lock verification. On a later visit, enter the account email on the login page and choose **Login with fingerprint / passkey**.

The server stores only the passkey credential's public key and metadata; it never receives or stores a fingerprint image or biometric template. The phone/browser performs biometric verification. Depending on the device, the prompt may use fingerprint, face recognition, or the device PIN/pattern.

Passkeys require HTTPS (Render's deployed URL already uses HTTPS) and a supported browser/device. Password login remains available as a fallback. Existing accounts are not automatically enrolled; each account must register its own passkey after logging in.

Optional environment overrides for deployments using a custom domain:

- `WEBAUTHN_RP_ID`: hostname only, e.g. `agrimind.example.com`.
- `WEBAUTHN_ORIGIN`: exact origin including scheme, e.g. `https://agrimind.example.com`.

When these are omitted, AgriMind derives them from the request host. Keep the RP ID and origin aligned with the exact domain users visit.
