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
from backend.sessions import SessionStore
from backend.owner_credentials import (
    consume_code, credentials, hash_password, member, new_totp_key, normalize_email, owner,
    password_matches, register_member, save_owner, totp_step, update_credentials,
)

COOKIE = "vanguard_session"
MFA_COOKIE = "vanguard_mfa"
GOOGLE_COOKIE = "vanguard_google"
SESSION_SECONDS = 8 * 60 * 60
REMEMBER_SECONDS = 30 * 24 * 60 * 60
PUBLIC = {"/signup", "/login", "/login/mfa", "/login/google", "/login/google/callback", "/assets/styles.css",
          "/assets/vanguard.svg", "/assets/favicon.svg"}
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
    "email-in-use": "That email is already in use.",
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


def install_login(app, engine, *, demo=False, linked_owner=False):
    cookie = "vanguard_demo_session" if demo else COOKIE
    mfa_cookie = "vanguard_demo_mfa" if demo else MFA_COOKIE
    google_cookie = "vanguard_demo_google" if demo else GOOGLE_COOKIE
    username = os.getenv("VANGUARD_LOGIN_USERNAME", "")
    initial_password = os.getenv("VANGUARD_LOGIN_PASSWORD", "")
    google_id = os.getenv("VANGUARD_GOOGLE_CLIENT_ID", "")
    google_secret = os.getenv("VANGUARD_GOOGLE_CLIENT_SECRET", "")
    google_email = normalize_email(os.getenv("VANGUARD_GOOGLE_EMAIL", ""))
    google_redirect = os.getenv("VANGUARD_GOOGLE_REDIRECT_URI", "")
    google_configured = all((google_id, google_secret, google_email, google_redirect))
    sessions = SessionStore(engine, cookie)
    mfa_pending, google_pending, enrollments = {}, {}, {}
    attempts = deque(maxlen=8)
    signups = deque(maxlen=8)

    def allow_attempt(attempts=attempts):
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
        return request.state.session

    async def check_password(value, record):
        if not value or len(value) > 512:
            return False
        if record["password_hash"]:
            return await run_in_threadpool(password_matches, value, record["password_hash"])
        return bool(initial_password) and secrets.compare_digest(value.encode(), initial_password.encode())

    def finish_sign_in(request, member_id=0, remember=False):
        attempts.clear()
        duration = REMEMBER_SECONDS if remember else SESSION_SECONDS
        token = sessions.issue(member_id, duration, request.cookies.get(cookie))
        response = RedirectResponse("/", status_code=303)
        set_cookie(response, request, cookie, token, duration)
        response.delete_cookie(mfa_cookie)
        return response

    def after_primary(request, record, member_id=0, remember=False):
        if not record["totp_key"]:
            return finish_sign_in(request, member_id, remember)
        token = pending(mfa_pending, (member_id, remember), 300)
        response = RedirectResponse("/login/mfa", status_code=303)
        set_cookie(response, request, mfa_cookie, token, 300, "lax")
        return response

    @app.middleware("http")
    async def require_login(request, call_next):
        path = request.url.path
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
                return JSONResponse({"detail": "Same-origin request required"}, status_code=403)
        token = request.cookies.get(cookie)
        dashboard = path == "/" and request.method == "GET"
        identity = None
        if token and not (path in PUBLIC and path.startswith("/assets/")):
            identity = await run_in_threadpool(sessions.resolve, token, dashboard)
        request.state.session = token if identity else None
        request.state.member_id, request.state.sign_in_briefing = identity or (None, False)
        if path not in PUBLIC and not identity:
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Sign in to continue"}, status_code=401)
            return RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
        if path.startswith("/assets/") and path.lower().endswith(".html"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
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
        google_button = '<a class="login-alternative" href="/login/google">Continue with Google</a>' if google_configured else ""
        return page("login.html", message=MESSAGES.get(status, ""), google=google_button,
                    sign_in_hint=("Use your Vanguard Analytics account or create one."
                                  if linked_owner else "Sign in or create your own workspace."))

    @app.post("/login", include_in_schema=False)
    async def sign_in(request: Request):
        fields = await form(request)
        if not allow_attempt():
            return RedirectResponse("/login?status=limited", status_code=303)
        record = owner(engine)
        name = fields.get("username", "").strip().casefold()
        expected = (record["email"] or username).casefold()
        member_id = 0
        if not expected or not secrets.compare_digest(name.encode(), expected.encode()):
            record = member(engine, email=normalize_email(name))
            member_id = record["id"] if record else 0
        if (not record or not await check_password(fields.get("password", ""), record)
                or credentials(engine, member_id) != record):
            return RedirectResponse("/login?status=invalid", status_code=303)
        return after_primary(request, record, member_id, fields.get("remember") == "yes")

    @app.get("/signup", include_in_schema=False)
    async def signup_page(request: Request):
        if current_session(request):
            return RedirectResponse("/", status_code=303)
        return page("signup.html", message="")

    @app.post("/signup", include_in_schema=False)
    async def signup(request: Request):
        if current_session(request):
            return RedirectResponse("/", status_code=303)
        fields = await form(request)
        if not allow_attempt(signups):
            return page("signup.html", message=MESSAGES["limited"])
        email = normalize_email(fields.get("email", ""))
        password = fields.get("password", "")
        if not email or not 12 <= len(password) <= 512 or password != fields.get("confirm"):
            return page("signup.html", message=ACCOUNT_MESSAGES["validation"])
        digest = await run_in_threadpool(hash_password, password)
        member_id = register_member(engine, email, digest, {username.casefold(), google_email})
        if member_id is None:
            return page("signup.html", message="That email is already in use. Sign in or use a different email.")
        return finish_sign_in(request, member_id, fields.get("remember") == "yes")

    @app.get("/login/mfa", include_in_schema=False)
    async def mfa_page(request: Request, status: str = ""):
        if lookup(mfa_pending, request.cookies.get(mfa_cookie, "")) is None:
            return RedirectResponse("/login?status=expired", status_code=303)
        return page("login-mfa.html", message=MESSAGES.get(status, ""))

    @app.post("/login/mfa", include_in_schema=False)
    async def verify_mfa(request: Request):
        fields = await form(request)
        token = request.cookies.get(mfa_cookie, "")
        attempt = lookup(mfa_pending, token)
        if attempt is None:
            return RedirectResponse("/login?status=expired", status_code=303)
        if not allow_attempt():
            return RedirectResponse("/login/mfa?status=limited", status_code=303)
        member_id, remember = attempt
        key = credentials(engine, member_id)["totp_key"]
        if not key or not consume_code(engine, key, fields.get("code", ""), member_id):
            return RedirectResponse("/login/mfa?status=code", status_code=303)
        mfa_pending.pop(token, None)
        return finish_sign_in(request, member_id, remember)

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
        set_cookie(response, request, google_cookie, token, 300, "lax")
        return response

    @app.get("/login/google/callback", include_in_schema=False)
    async def google_callback(request: Request, code: str = "", state: str = ""):
        failure = RedirectResponse("/login?status=google", status_code=303)
        failure.delete_cookie(google_cookie)
        token = request.cookies.get(google_cookie, "")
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
        response.delete_cookie(google_cookie)
        return response

    @app.get("/account/sign-in", include_in_schema=False)
    async def account_page(request: Request, status: str = ""):
        member_id = request.state.member_id
        if demo and member_id == 0:
            return RedirectResponse("/#settings", status_code=303)
        record = credentials(engine, member_id)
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
                    google_status="Available" if google_configured and member_id == 0 else "Not configured")

    @app.post("/account/sign-in", include_in_schema=False)
    async def update_account(request: Request):
        member_id = request.state.member_id
        if demo and member_id == 0:
            return RedirectResponse("/#settings", status_code=303)
        fields = await form(request)

        def redirect(status):
            return RedirectResponse("/account/sign-in?status=" + status, status_code=303)

        if not allow_attempt():
            return redirect("limited")
        session = current_session(request)
        record = credentials(engine, member_id)
        if (not await check_password(fields.get("current_password", ""), record)
                or sessions.resolve(session) is None or credentials(engine, member_id) != record):
            return redirect("password")
        action, code = fields.get("action"), fields.get("code", "")
        if action == "save":
            email = normalize_email(fields.get("email", ""))
            new_password = fields.get("password", "")
            if not email or not 12 <= len(new_password) <= 512 or new_password != fields.get("confirm"):
                return redirect("validation")
            digest = await run_in_threadpool(hash_password, new_password)
            if sessions.resolve(session) is None or credentials(engine, member_id) != record:
                return redirect("password")
            if (member_id and email in {google_email, username.casefold()}) or not update_credentials(
                engine, member_id, keep_session=session, email=email, password_hash=digest,
            ):
                return redirect("email-in-use")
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
            update_credentials(engine, member_id, keep_session=session, totp_key=key, last_step=step)
            status = "enabled"
        elif action == "disable" and record["totp_key"]:
            if not consume_code(engine, record["totp_key"], code, member_id):
                return redirect("code")
            update_credentials(engine, member_id, keep_session=session, totp_key="", last_step=-1)
            status = "disabled"
        else:
            return redirect("validation")
        attempts.clear()
        for token, (_, identity) in list(mfa_pending.items()):
            if identity[0] == member_id:
                del mfa_pending[token]
        enrollments.pop(session, None)
        return redirect(status)

    @app.post("/logout", include_in_schema=False)
    async def sign_out(request: Request):
        token = request.cookies.get(cookie, "")
        sessions.logout(token)
        enrollments.pop(token, None)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(cookie)
        return response
