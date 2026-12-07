"""Persistent owner credentials and authenticator codes for the private workspace."""

import base64
import hashlib
import hmac
import re
import secrets
import time

from sqlalchemy import Column, Integer, String, Table, select, update
from sqlalchemy.dialects.sqlite import insert

from backend.database import metadata

owner_credentials = Table(
    "owner_credentials", metadata,
    Column("id", Integer, primary_key=True),
    Column("email", String, nullable=False, default=""),
    Column("password_hash", String, nullable=False, default=""),
    Column("totp_key", String, nullable=False, default=""),
    Column("last_step", Integer, nullable=False, default=-1),
    Column("google_subject", String, nullable=False, default=""),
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
        connection.execute(insert(owner_credentials).values(id=1, **changes).on_conflict_do_update(
            index_elements=[owner_credentials.c.id], set_=changes,
        ))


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


def consume_code(engine, key, code):
    step = totp_step(key, code)
    if step is None:
        return False
    with engine.begin() as connection:
        result = connection.execute(update(owner_credentials).where(
            owner_credentials.c.id == 1, owner_credentials.c.totp_key == key,
            owner_credentials.c.last_step < step,
        ).values(last_step=step))
        return result.rowcount == 1
