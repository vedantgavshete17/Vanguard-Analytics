"""Owner sign-in, account setup, and Google authorization-code flow."""

import base64
import hashlib
import os
import secrets
import time
from collections import deque
from html import escape
from urllib.parse import parse_qs, urlencode

import httpx
from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from backend.database import ROOT
from backend.owner_credentials import (
    consume_code, hash_password, new_totp_key, normalize_email, owner,
    password_matches, save_owner, totp_step,
)

COOKIE = "vanguard_session"
MFA_COOKIE = "vanguard_mfa"
GOOGLE_COOKIE = "vanguard_google"
SESSION_SECONDS = 8 * 60 * 60
PUBLIC = {"/login", "/login/mfa", "/login/google", "/login/google/callback", "/assets/styles.css"}
MESSAGES = {
    "invalid": "Check your email or username and password.",
    "unconfigured": "Set the initial workspace credentials in the local .env file, then restart the server.",
    "limited": "Too many attempts. Try again in one minute.",
    "google": "Google sign-in could not be verified for this workspace.",
    "code": "Enter a current, unused code from your authenticator app.",
    "expired": "Your sign-in attempt expired. Sign in again.",
}
ACCOUNT_MESSAGES = {
    "saved": "Email and password saved.",
    "enabled": "Authenticator MFA enabled.",
    "disabled": "Authenticator MFA disabled.",
    "password": "Enter your current workspace password.",
    "validation": "Enter a valid email and matching passwords of at least 12 characters.",
    "email-first": "Set up an email and password before enabling MFA.",
    "code": MESSAGES["code"],
    "limited": MESSAGES["limited"],
}


def page(name, **values):
    html = (ROOT / "frontend" / name).read_text(encoding="utf-8-sig")
    for key, value in values.items():
        html = html.replace("{{" + key + "}}", value)
    return HTMLResponse(html)


async def form(request):
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Use the workspace form")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            raise HTTPException(413, "Request is too large")
        body.extend(chunk)
    return {key: values[0] for key, values in parse_qs(body.decode(errors="replace")).items()}


def set_cookie(response, request, name, value, seconds, same_site="strict"):
    response.set_cookie(name, value, max_age=seconds, httponly=True,
                        samesite=same_site, secure=request.url.scheme == "https")


def install_login(app, engine):
    username = os.getenv("VANGUARD_LOGIN_USERNAME", "")
    initial_password = os.getenv("VANGUARD_LOGIN_PASSWORD", "")
    google_id = os.getenv("VANGUARD_GOOGLE_CLIENT_ID", "")
    google_secret = os.getenv("VANGUARD_GOOGLE_CLIENT_SECRET", "")
    google_email = normalize_email(os.getenv("VANGUARD_GOOGLE_EMAIL", ""))
    google_redirect = os.getenv("VANGUARD_GOOGLE_REDIRECT_URI", "")
    google_configured = all((google_id, google_secret, google_email, google_redirect))
    sessions, mfa_pending, google_pending, enrollments = {}, {}, {}, {}
    attempts = deque(maxlen=8)

    def allow_attempt():
        now = time.monotonic()
        if len(attempts) == attempts.maxlen and now - attempts[0] < 60:
            return False
        attempts.append(now)
        return True

    def pending(store, payload, seconds):
        now = time.monotonic()
        for token, (expiry, _) in list(store.items()):
            if expiry <= now:
                del store[token]
        if len(store) >= 128:
            store.pop(next(iter(store)))
        token = secrets.token_urlsafe(32)
        store[token] = (now + seconds, payload)
        return token

    def lookup(store, token):
        expiry, payload = store.get(token, (0, None))
        if expiry <= time.monotonic():
            store.pop(token, None)
            return None
        return payload

    def current_session(request):
        token = request.cookies.get(COOKIE, "")
        return token if lookup(sessions, token) else None

    async def check_password(value, record):
        if not value or len(value) > 512:
            return False
        if record["password_hash"]:
            return await run_in_threadpool(password_matches, value, record["password_hash"])
        return bool(initial_password) and secrets.compare_digest(value.encode(), initial_password.encode())

    def finish_sign_in(request):
        attempts.clear()
        sessions.pop(request.cookies.get(COOKIE, ""), None)
        token = pending(sessions, True, SESSION_SECONDS)
        response = RedirectResponse("/", status_code=303)
        set_cookie(response, request, COOKIE, token, SESSION_SECONDS)
        response.delete_cookie(MFA_COOKIE)
        return response

    def after_primary(request, record):
        if not record["totp_key"]:
            return finish_sign_in(request)
        token = pending(mfa_pending, True, 300)
        response = RedirectResponse("/login/mfa", status_code=303)
        set_cookie(response, request, MFA_COOKIE, token, 300, "lax")
        return response

    @app.middleware("http")
    async def require_login(request, call_next):
        path = request.url.path
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
                return JSONResponse({"detail": "Same-origin request required"}, status_code=403)
        if path not in PUBLIC and not current_session(request):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Sign in to continue"}, status_code=401)
            return RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        if not path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = (
                "no-referrer" if path == "/login/google/callback" else "same-origin"
            )
        return response

    @app.get("/login", include_in_schema=False)
    async def login_page(request: Request, status: str = ""):
        if current_session(request):
            return RedirectResponse("/", status_code=303)
        record = owner(engine)
        configured = bool(record["password_hash"] or (username and initial_password) or google_configured)
        google_button = '<a class="login-alternative" href="/login/google">Continue with Google</a>' if google_configured else ""
        return page("login.html", message=MESSAGES.get(status if configured else "unconfigured", ""),
                    google=google_button)

    @app.post("/login", include_in_schema=False)
    async def sign_in(request: Request):
        fields = await form(request)
        if not allow_attempt():
            return RedirectResponse("/login?status=limited", status_code=303)
        record = owner(engine)
        name = fields.get("username", "").strip()
        expected = record["email"] or username
        if not expected:
            return RedirectResponse("/login?status=unconfigured", status_code=303)
        valid_password = await check_password(fields.get("password", ""), record)
        valid_name = secrets.compare_digest(name.casefold().encode(), expected.casefold().encode())
        if not (valid_name and valid_password) or owner(engine) != record:
            return RedirectResponse("/login?status=invalid", status_code=303)
        return after_primary(request, record)

    @app.get("/login/mfa", include_in_schema=False)
    async def mfa_page(request: Request, status: str = ""):
        if not lookup(mfa_pending, request.cookies.get(MFA_COOKIE, "")):
            return RedirectResponse("/login?status=expired", status_code=303)
        return page("login-mfa.html", message=MESSAGES.get(status, ""))

    @app.post("/login/mfa", include_in_schema=False)
    async def verify_mfa(request: Request):
        fields = await form(request)
        token = request.cookies.get(MFA_COOKIE, "")
        if not lookup(mfa_pending, token):
            return RedirectResponse("/login?status=expired", status_code=303)
        if not allow_attempt():
            return RedirectResponse("/login/mfa?status=limited", status_code=303)
        key = owner(engine)["totp_key"]
        if not key or not consume_code(engine, key, fields.get("code", "")):
            return RedirectResponse("/login/mfa?status=code", status_code=303)
        mfa_pending.pop(token, None)
        return finish_sign_in(request)

    @app.get("/login/google", include_in_schema=False)
    async def google_start(request: Request):
        if not google_configured or current_session(request):
            return RedirectResponse("/login", status_code=303)
        verifier = secrets.token_urlsafe(48)
        state = secrets.token_urlsafe(32)
        token = pending(google_pending, (state, verifier), 300)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode({
            "client_id": google_id, "redirect_uri": google_redirect, "response_type": "code",
            "scope": "openid email", "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256", "login_hint": google_email,
        })
        response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + query, status_code=303)
        set_cookie(response, request, GOOGLE_COOKIE, token, 300, "lax")
        return response

    @app.get("/login/google/callback", include_in_schema=False)
    async def google_callback(request: Request, code: str = "", state: str = ""):
        failure = RedirectResponse("/login?status=google", status_code=303)
        failure.delete_cookie(GOOGLE_COOKIE)
        token = request.cookies.get(GOOGLE_COOKIE, "")
        flow = lookup(google_pending, token)
        if not google_configured or not code or not flow or not secrets.compare_digest(state.encode(), flow[0].encode()):
            return failure
        google_pending.pop(token, None)
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                exchange = await client.post("https://oauth2.googleapis.com/token", data={
                    "client_id": google_id, "client_secret": google_secret, "redirect_uri": google_redirect,
                    "grant_type": "authorization_code", "code": code, "code_verifier": flow[1],
                })
                exchange.raise_for_status()
                info = await client.get("https://openidconnect.googleapis.com/v1/userinfo",
                                         headers={"Authorization": "Bearer " + exchange.json()["access_token"]})
                info.raise_for_status()
                claims = info.json()
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return failure
        if not isinstance(claims, dict):
            return failure
        subject = claims.get("sub")
        email = claims.get("email")
        if (claims.get("email_verified") is not True or not isinstance(subject, str) or not subject
                or not isinstance(email, str) or normalize_email(email) != google_email):
            return failure
        record = owner(engine)
        if record["google_subject"]:
            if record["google_subject"] != subject:
                return failure
        else:
            if not (google_email.endswith("@gmail.com") or claims.get("hd")):
                return failure
            save_owner(engine, google_subject=subject)
        response = after_primary(request, record)
        response.delete_cookie(GOOGLE_COOKIE)
        return response

    @app.get("/account/sign-in", include_in_schema=False)
    async def account_page(request: Request, status: str = ""):
        record = owner(engine)
        session = current_session(request)
        key = lookup(enrollments, session)
        if record["totp_key"]:
            mfa_fields = (
                '<label>Authenticator code<input name="code" inputmode="numeric" pattern="[0-9]{6}" required></label>'
                '<button type="submit" name="action" value="disable">Disable MFA</button>'
            )
        elif key:
            mfa_fields = (
                '<p>Add a time-based account in your authenticator app using this setup key.</p>'
                f'<p><code>{key}</code></p>'
                '<label>Authenticator code<input name="code" inputmode="numeric" pattern="[0-9]{6}" required></label>'
                '<button type="submit" name="action" value="enable">Verify and enable MFA</button>'
            )
        else:
            mfa_fields = '<button type="submit" name="action" value="start">Set up authenticator MFA</button>'
        return page("account-sign-in.html", email=escape(record["email"], quote=True),
                    message=ACCOUNT_MESSAGES.get(status, ""), mfa_fields=mfa_fields,
                    mfa_status="Enabled" if record["totp_key"] else "Off",
                    google_status="Available" if google_configured else "Not configured")

    @app.post("/account/sign-in", include_in_schema=False)
    async def update_account(request: Request):
        fields = await form(request)

        def redirect(status):
            return RedirectResponse("/account/sign-in?status=" + status, status_code=303)

        if not allow_attempt():
            return redirect("limited")
        session = current_session(request)
        record = owner(engine)
        if (not await check_password(fields.get("current_password", ""), record)
                or not current_session(request) or owner(engine) != record):
            return redirect("password")
        action, code = fields.get("action"), fields.get("code", "")
        if action == "save":
            email = normalize_email(fields.get("email", ""))
            new_password = fields.get("password", "")
            if not email or not 12 <= len(new_password) <= 512 or new_password != fields.get("confirm"):
                return redirect("validation")
            digest = await run_in_threadpool(hash_password, new_password)
            if not current_session(request) or owner(engine) != record:
                return redirect("password")
            save_owner(engine, email=email, password_hash=digest)
            status = "saved"
        elif action == "start" and not record["totp_key"]:
            if not record["password_hash"]:
                return redirect("email-first")
            enrollments[session] = (time.monotonic() + 600, new_totp_key())
            attempts.clear()
            return RedirectResponse("/account/sign-in", status_code=303)
        elif action == "enable" and not record["totp_key"]:
            key = lookup(enrollments, session)
            step = totp_step(key, code) if key else None
            if step is None:
                return redirect("code")
            save_owner(engine, totp_key=key, last_step=step)
            status = "enabled"
        elif action == "disable" and record["totp_key"]:
            if not consume_code(engine, record["totp_key"], code):
                return redirect("code")
            save_owner(engine, totp_key="", last_step=-1)
            status = "disabled"
        else:
            return redirect("validation")
        attempts.clear()
        mfa_pending.clear()
        enrollments.clear()
        for token in list(sessions):
            if token != session:
                del sessions[token]
        return redirect(status)

    @app.post("/logout", include_in_schema=False)
    async def sign_out(request: Request):
        token = request.cookies.get(COOKIE, "")
        sessions.pop(token, None)
        enrollments.pop(token, None)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE)
        return response
