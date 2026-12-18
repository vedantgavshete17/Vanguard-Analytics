"""Persistent owner credentials and authenticator codes for the private workspace."""

import base64
import hashlib
import hmac
import re
import secrets
import time
from uuid import uuid4

from sqlalchemy import Column, Integer, String, Table, delete, select, update

from backend.database import lock_workspace, upsert, metadata
from backend.sessions import digest, sessions

owner_credentials = Table(
    "owner_credentials", metadata,
    Column("id", Integer, primary_key=True),
    Column("email", String, nullable=False, default=""),
    Column("password_hash", String, nullable=False, default=""),
    Column("totp_key", String, nullable=False, default=""),
    Column("last_step", Integer, nullable=False, default=-1),
    Column("google_subject", String, nullable=False, default=""),
)
member_credentials = Table(
    "member_credentials", metadata,
    Column("id", Integer, primary_key=True),
    Column("email", String, nullable=False, unique=True),
    Column("storage_key", String, nullable=False, unique=True, default=lambda: uuid4().hex),
    Column("password_hash", String, nullable=False),
    Column("totp_key", String, nullable=False, default=""),
    Column("last_step", Integer, nullable=False, default=-1),
    sqlite_autoincrement=True,
)
EMPTY = {"email": "", "password_hash": "", "totp_key": "", "last_step": -1, "google_subject": ""}


def normalize_email(value):
    email = value.strip().casefold()
    if len(email) <= 254 and re.fullmatch(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+", email):
        return email
    return ""

def owner(engine):
    with engine.connect() as connection:
        row = connection.execute(select(owner_credentials).where(owner_credentials.c.id == 1)).mappings().first()
        return dict(row) if row else EMPTY


def save_owner(engine, **changes):
    with engine.begin() as connection:
        connection.execute(upsert(connection, owner_credentials).values(id=1, **changes).on_conflict_do_update(
            index_elements=[owner_credentials.c.id], set_=changes,
        ))


def member(engine, *, member_id=None, email=None):
    condition = member_credentials.c.id == member_id if member_id is not None else member_credentials.c.email == email
    with engine.connect() as connection:
        row = connection.execute(select(member_credentials).where(condition)).mappings().first()
        return dict(row) if row else None


def credentials(engine, member_id):
    return member(engine, member_id=member_id) if member_id else owner(engine)


def register_member(engine, email, digest, reserved_emails):
    with engine.begin() as connection:
        lock_workspace(connection)
        owner_email = connection.scalar(select(owner_credentials.c.email).where(owner_credentials.c.id == 1))
        if email in reserved_emails or email == owner_email:
            return None
        result = connection.execute(upsert(connection, member_credentials).values(
            email=email, password_hash=digest,
        ).on_conflict_do_nothing(index_elements=[member_credentials.c.email]))
        return result.inserted_primary_key[0] if result.rowcount else None


def update_credentials(engine, member_id, *, keep_session=None, **changes):
    with engine.begin() as connection:
        lock_workspace(connection)
        if "email" in changes:
            email = changes["email"]
            if member_id:
                taken = connection.scalar(select(owner_credentials.c.email).where(owner_credentials.c.id == 1))
                conflict = taken == email
            else:
                conflict = connection.scalar(select(member_credentials.c.id).where(
                    member_credentials.c.email == email,
                )) is not None
            if conflict:
                return False
        revoke = delete(sessions).where(sessions.c.member_id == member_id)
        if keep_session:
            revoke = revoke.where(sessions.c.digest != digest(keep_session))
        connection.execute(revoke)
        if member_id:
            result = connection.execute(update(member_credentials).where(
                member_credentials.c.id == member_id,
            ).values(**changes))
            return result.rowcount == 1
        connection.execute(upsert(connection, owner_credentials).values(id=1, **changes).on_conflict_do_update(
            index_elements=[owner_credentials.c.id], set_=changes,
        ))
        return True


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=64 * 1024**2)
    return f"{salt}:{digest.hex()}"


def password_matches(password, stored):
    return bool(stored) and secrets.compare_digest(hash_password(password, stored.split(":")[0]), stored)


def new_totp_key():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp_code(key, step):
    digest = hmac.digest(base64.b32decode(key), step.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1_000_000:06d}"


def totp_step(key, code):
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    step = int(time.time()) // 30
    for candidate in (step, step - 1, step + 1):
        if secrets.compare_digest(totp_code(key, candidate), code):
            return candidate
    return None


def consume_code(engine, key, code, member_id=0):
    step = totp_step(key, code)
    if step is None:
        return False
    table = member_credentials if member_id else owner_credentials
    with engine.begin() as connection:
        result = connection.execute(update(table).where(
            table.c.id == (member_id or 1), table.c.totp_key == key,
            table.c.last_step < step,
        ).values(last_step=step))
        return result.rowcount == 1
